#!/usr/bin/env python3
"""
firebase_sync.py  --  Firestore storage, caregiver authentication & real-time notifications (matches ER diagram Figure 4.5)

Firestore layout (matching Figure 4.5 ER Diagram):
    patients/{patient_id}                                  PATIENT
        patient_id (PK), name, age, language, caregiver_id, calibration_profile, created_at, last_seen
    caregivers/{caregiver_id}                              CAREGIVER
        caregiver_id (PK), name, email, phone, patient_id (FK), patient_ids[],
        auth_salt, auth_iterations, auth_hash
    patients/{patient_id}/medication_schedule/{med_id}     MEDICATION SCHEDULE
        med_id (PK), patient_id (FK), med_name, dosage, time, status (+ times/active aliases)
    patients/{patient_id}/calibration/current              EYE CALIBRATION (mirrored to patient.calibration_profile)
    patients/{patient_id}/appliance_logs/{log_id}          APPLIANCE CONTROL LOG
        log_id (PK), patient_id (FK), appliance, command, timestamp (int), command_source
    patients/{patient_id}/sos_alerts/{alert_id}            SOS ALERT LOG
        alert_id (PK), patient_id (FK), timestamp (int), status ("active"/"acknowledged"), message, category, source
    patients/{patient_id}/notifications/{notif_id}         CAREGIVER SELECTION NOTIFICATIONS (patient log)
    caregivers/{caregiver_id}/notifications/{notif_id}     CAREGIVER INBOX NOTIFICATIONS (mirrored per caregiver)
"""

import hashlib
import hmac
import logging
import queue
import secrets
import threading
import time

log = logging.getLogger("aac.firebase")

try:
    from google.cloud.firestore_v1.base_query import FieldFilter
except ImportError:  # pragma: no cover
    FieldFilter = None


def _where_eq(col_ref, field, value):
    if FieldFilter is not None:
        return col_ref.where(filter=FieldFilter(field, "==", value))
    return col_ref.where(field, "==", value)


class FirebaseStore:
    def __init__(self, key_path, patient_id="patient_1", patient_name="Patient", caregiver_id="caregiver_1",
                 caregiver_name="Caregiver", caregiver_email="", caregiver_phone="",
                 family_phone="", patient_age=0, patient_language="English",
                 on_remote_notification=None):
        self.patient_id, self.patient_name = patient_id, patient_name
        self.patient_age, self.patient_language = int(patient_age or 0), str(patient_language or "English")
        self.caregiver_id, self.caregiver_name = caregiver_id, caregiver_name
        self.caregiver_email, self.caregiver_phone = str(caregiver_email or ""), str(caregiver_phone or "")
        self.family_phone = str(family_phone or self.caregiver_phone or "")
        self.onboarding_completed = False
        self.on_remote_notification = on_remote_notification
        self.ok, self.state = False, "off"
        self.db = None
        self._fs = None
        self._q = queue.Queue(maxsize=1000)
        self._open_sos = None                         # document id of the newest active SOS alert
        self.medications = []                         # cached list of active schedules (refreshed in background)
        self._med_lock = threading.Lock()
        self._deleted_med_ids = set()                 # suppresses resurrection if delete was queued offline/429
        self.family_members = []                      # cached list of patient's family contacts in Firestore
        self._fam_lock = threading.Lock()
        self._reminded = set()                        # (medicine id, 'date HH:MM') already announced
        self._notif_lock = threading.Lock()
        self.notif_sent_count = 0
        self.notif_acked_count = 0
        self.ops_logged_count = 0
        self.last_notif_id = ""
        self.last_notif_error = ""
        self._seen_remote_notifs = set()
        self._watch_cg = None
        self._watch_pat = None
        self._watch_fam = None
        self.on_pair_update = None
        self.caregiver_profile = {
            "caregiver_id": self.caregiver_id,
            "name": self.caregiver_name,
            "email": self.caregiver_email,
            "phone": self.caregiver_phone,
            "patient_id": self.patient_id,
            "has_password": False,
        }
        self.patient_profile = {
            "patient_id": self.patient_id,
            "name": self.patient_name,
            "age": self.patient_age,
            "language": self.patient_language,
        }
        try:
            import firebase_admin
            from firebase_admin import credentials, firestore
        except ImportError:
            self.state = "firebase-admin missing (pip install firebase-admin)"
            log.warning(self.state)
            return
        try:
            if not firebase_admin._apps:
                firebase_admin.initialize_app(credentials.Certificate(key_path))
            self._fs = firestore
            self.db = firestore.client()
            self.ok, self.state = True, "connected"
        except Exception as exc:  # noqa: BLE001
            self.state = "not connected (%s)" % str(exc)[:80]
            log.warning("Firebase: %s", self.state)
            return
        self._init_docs()
        threading.Thread(target=self._worker, name="firebase-writer", daemon=True).start()
        threading.Thread(target=self._med_poll, name="firebase-meds", daemon=True).start()
        self._refresh_family_members_once()
        self._start_notif_watch()
        self._start_pair_watch()
        self._start_family_watch()

    # ---------------------------------------------------------------- helpers
    def _patient(self):
        return self.db.collection("patients").document(self.patient_id)

    def _caregiver(self, cg_id=None):
        return self.db.collection("caregivers").document(cg_id or self.caregiver_id)

    def _queue(self, fn, *args):
        if not self.ok:
            return
        try:
            self._q.put_nowait((fn, args))
        except queue.Full:
            log.warning("Firebase queue full - dropped one write")

    def _worker(self):
        while True:
            fn, args = self._q.get()
            try:
                for wait in (0, 2, 5, 15, 30):
                    if wait:
                        time.sleep(wait)
                    try:
                        fn(*args)
                        self.state = "connected (last write %s)" % time.strftime("%H:%M:%S")
                        break
                    except Exception as exc:  # noqa: BLE001
                        self.state = "retrying (%s)" % str(exc)[:60]
                else:
                    log.error("Firebase write failed permanently: %s", self.state)
            finally:
                self._q.task_done()

    # ---------------------------------------------------------------- PATIENT / CAREGIVER
    def _init_docs(self):
        """Ensure Patient & Caregiver entities match the ER diagram cleanly without overwriting saved DB fields."""
        try:
            ts = self._fs.SERVER_TIMESTAMP
            cg_ref = self._caregiver()
            cg_snap = cg_ref.get()
            cg_doc = cg_snap.to_dict() if cg_snap.exists else {}
            if cg_doc:
                self.caregiver_name = str(cg_doc.get("name") or self.caregiver_name)
                self.caregiver_email = str(cg_doc.get("email") or self.caregiver_email)
                self.caregiver_phone = str(cg_doc.get("phone") or self.caregiver_phone)
            cg_update = {
                "caregiver_id": self.caregiver_id,
                "name": self.caregiver_name,
                "email": self.caregiver_email,
                "phone": self.caregiver_phone,
                "patient_id": self.patient_id,
                "patient_name": self.patient_name,
                "patient_ids": self._fs.DELETE_FIELD,
                "max_patients": 1,
            }
            cg_ref.set(cg_update, merge=True)
            self.caregiver_profile = {
                "caregiver_id": self.caregiver_id,
                "name": self.caregiver_name,
                "email": self.caregiver_email,
                "phone": self.caregiver_phone,
                "patient_id": self.patient_id,
                "patient_name": self.patient_name,
                "has_password": bool(cg_doc.get("auth_hash") and cg_doc.get("auth_salt")),
            }

            p_ref = self._patient()
            p_snap = p_ref.get()
            p_doc = p_snap.to_dict() if p_snap.exists else {}
            if p_doc:
                self.patient_name = str(p_doc.get("name") or self.patient_name)
                if p_doc.get("age") is not None:
                    try:
                        self.patient_age = int(p_doc.get("age", 0))
                    except (TypeError, ValueError):
                        pass
                if p_doc.get("language"):
                    self.patient_language = str(p_doc["language"])
                if p_doc.get("family_phone"):
                    self.family_phone = str(p_doc["family_phone"])
                if "onboarding_completed" in p_doc:
                    self.onboarding_completed = bool(p_doc["onboarding_completed"])
            p_update = {
                "patient_id": self.patient_id,
                "name": self.patient_name,
                "age": self.patient_age,
                "language": self.patient_language,
                "family_phone": self.family_phone,
                "caregiver_id": self.caregiver_id,
                "caregiver_name": self.caregiver_name,
                "caregiver_email": self.caregiver_email,
                "last_seen": ts,
            }
            if not p_snap.exists:
                p_update["created_at"] = ts
            p_ref.set(p_update, merge=True)
            cg_ref.set({"patient_id": self.patient_id, "patient_name": self.patient_name}, merge=True)
            self.patient_profile = {
                "patient_id": self.patient_id,
                "name": self.patient_name,
                "age": self.patient_age,
                "language": self.patient_language,
                "family_phone": self.family_phone,
                "onboarding_completed": self.onboarding_completed,
            }
        except Exception as exc:  # noqa: BLE001
            log.warning("Firebase init docs warning: %s", exc)

    def update_patient_profile(self, name=None, age=None, language=None, family_phone=None, onboarding_completed=None):
        """Updates Patient document in Firestore (ER diagram: patient_id, name, age, language, calibration_profile)."""
        if name is not None and str(name).strip():
            self.patient_name = str(name).strip()
        if age is not None:
            try:
                self.patient_age = max(0, int(age))
            except (TypeError, ValueError):
                pass
        if language is not None and str(language).strip():
            self.patient_language = str(language).strip()
        if family_phone is not None:
            self.family_phone = str(family_phone).strip()
        if onboarding_completed is not None:
            self.onboarding_completed = bool(onboarding_completed)
        self.patient_profile = {
            "patient_id": self.patient_id,
            "name": self.patient_name,
            "age": self.patient_age,
            "language": self.patient_language,
            "family_phone": self.family_phone,
            "onboarding_completed": self.onboarding_completed,
        }
        if not self.ok:
            return dict(self.patient_profile)
        payload = dict(self.patient_profile)
        payload["caregiver_name"] = self.caregiver_name
        payload["updated_at"] = self._fs.SERVER_TIMESTAMP
        self._queue(lambda: (
            self._patient().set(payload, merge=True),
            self._caregiver().set({"patient_name": self.patient_name}, merge=True),
        ))
        return dict(self.patient_profile)

    def update_caregiver_profile(self, name=None, phone=None):
        """Updates active Caregiver name/phone in Firestore and mirrors caregiver_name on the paired Patient."""
        if name is not None and str(name).strip():
            self.caregiver_name = str(name).strip()
        if phone is not None:
            self.caregiver_phone = str(phone).strip()
        self.caregiver_profile = {
            **self.caregiver_profile,
            "name": self.caregiver_name,
            "phone": self.caregiver_phone,
        }
        if self.ok:
            cg_upd = {"name": self.caregiver_name, "phone": self.caregiver_phone, "updated_at": self._fs.SERVER_TIMESTAMP}
            pat_upd = {"caregiver_name": self.caregiver_name}
            self._queue(lambda c=cg_upd, p=pat_upd: (
                self._caregiver().set(c, merge=True),
                self._patient().set(p, merge=True),
            ))
        return dict(self.caregiver_profile)

    def touch(self):
        """Update patient.last_seen on explicit events."""
        self._queue(lambda: self._patient().set({"last_seen": self._fs.SERVER_TIMESTAMP}, merge=True))

    # ---------------------------------------------------------------- CAREGIVER DATABASE AUTHENTICATION
    def _find_caregiver_doc(self, identifier=None, raise_on_error=False):
        """Find caregiver document in Firestore by email, caregiver_id, or linked patient_id."""
        if not self.ok:
            return None, None
        ident = str(identifier or "").strip()
        last_exc = None
        if ident:
            ident_low = ident.lower()
            try:
                docs = list(_where_eq(self.db.collection("caregivers"), "email", ident_low).limit(1).stream())
                if docs:
                    return docs[0].id, docs[0].to_dict() or {}
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
            try:
                snap = self.db.collection("caregivers").document(ident).get()
                if snap.exists:
                    return snap.id, snap.to_dict() or {}
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
        # Default / patient-linked caregiver
        if not ident:
            try:
                snap = self._caregiver().get()
                if snap.exists:
                    return snap.id, snap.to_dict() or {}
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
            try:
                docs = list(_where_eq(self.db.collection("caregivers"), "patient_id", self.patient_id).limit(1).stream())
                if docs:
                    return docs[0].id, docs[0].to_dict() or {}
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
        if raise_on_error and last_exc is not None:
            raise last_exc
        return None, None

    def get_caregiver_auth(self, identifier=None):
        """Returns caregiver profile & whether Firebase DB password hash is configured."""
        if not self.ok:
            return dict(self.caregiver_profile)
        cg_id, doc = self._find_caregiver_doc(identifier)
        if not doc:
            return dict(self.caregiver_profile)
        has_pw = bool(doc.get("auth_hash") and doc.get("auth_salt"))
        prof = {
            "caregiver_id": cg_id or self.caregiver_id,
            "name": str(doc.get("name") or self.caregiver_name),
            "email": str(doc.get("email") or ""),
            "phone": str(doc.get("phone") or ""),
            "patient_id": str(doc.get("patient_id") or self.patient_id),
            "has_password": has_pw,
        }
        if prof["caregiver_id"] == self.caregiver_id or not identifier:
            self.caregiver_profile = prof
            self.caregiver_name = prof["name"]
            self.caregiver_email = prof["email"]
            self.caregiver_phone = prof["phone"]
        return prof

    def register_caregiver(self, name, email, phone, auth_salt, auth_iterations, auth_hash, caregiver_id=None,
                           create_new_if_different_email=True, patient_id=None, patient_name=None,
                           patient_age=None, patient_language=None, family_phone=None,
                           allow_existing_overwrite=False):
        """Creates or updates Caregiver document enforcing strict 1:1 Caregiver <-> Patient linking."""
        if not self.ok:
            return {"ok": False, "error": "Firebase database is not connected."}
        clean_name = str(name or "").strip() or "Caregiver"
        clean_email = str(email or "").strip().lower()
        clean_phone = str(phone or "").strip()
        cg_id = str(caregiver_id or self.caregiver_id or "caregiver_1").strip()
        pat_id = str(patient_id or self.patient_id or "patient_1").strip()
        p_name = str(patient_name).strip() if (patient_name is not None and str(patient_name).strip()) else self.patient_name
        p_age = self.patient_age if patient_age is None else max(0, int(patient_age or 0))
        p_lang = str(patient_language).strip() if (patient_language is not None and str(patient_language).strip()) else self.patient_language
        f_phone = str(family_phone).strip() if family_phone is not None else (clean_phone or self.family_phone)
        pair_changed = False
        try:
            if clean_email:
                existing = list(_where_eq(self.db.collection("caregivers"), "email", clean_email).limit(1).stream())
                if existing:
                    ex_doc = existing[0].to_dict() or {}
                    ex_pat_id = str(ex_doc.get("patient_id") or pat_id)
                    ex_pat_name = str(ex_doc.get("patient_name") or p_name)
                    if not allow_existing_overwrite and ex_doc.get("auth_hash"):
                        return {
                            "ok": False,
                            "already_exists": True,
                            "error": "Caregiver email '%s' is already registered with patient '%s'. One caregiver can only have one patient — please Sign In or reset password." % (clean_email, ex_pat_name),
                        }
                    cg_id = existing[0].id
                    pat_id = ex_pat_id
                elif create_new_if_different_email:
                    cur_snap = self.db.collection("caregivers").document(cg_id).get()
                    cur_email = str((cur_snap.to_dict() or {}).get("email") or "").strip().lower() if cur_snap.exists else ""
                    if cur_email and cur_email != clean_email:
                        suffix = hashlib.sha256(clean_email.encode("utf-8")).hexdigest()[:10]
                        cg_id = "cg_" + suffix
                        pat_id = "pat_" + suffix
                        pair_changed = True
            if cg_id != self.caregiver_id or pat_id != self.patient_id:
                pair_changed = True
            ts = self._fs.SERVER_TIMESTAMP
            doc_data = {
                "caregiver_id": cg_id,
                "name": clean_name,
                "email": clean_email,
                "phone": clean_phone,
                "patient_id": pat_id,
                "patient_name": p_name,
                "patient_ids": self._fs.DELETE_FIELD,
                "max_patients": 1,
                "auth_salt": auth_salt,
                "auth_iterations": int(auth_iterations),
                "auth_hash": auth_hash,
                "auth_updated_at": ts,
            }
            self.db.collection("caregivers").document(cg_id).set(doc_data, merge=True)
            p_doc = {
                "patient_id": pat_id,
                "name": p_name,
                "age": p_age,
                "language": p_lang,
                "family_phone": f_phone,
                "caregiver_id": cg_id,
                "caregiver_name": clean_name,
                "caregiver_email": clean_email,
                "last_seen": ts,
                "updated_at": ts,
            }
            p_ref = self.db.collection("patients").document(pat_id)
            if not p_ref.get().exists:
                p_doc["created_at"] = ts
            p_ref.set(p_doc, merge=True)

            self.caregiver_id = cg_id
            self.caregiver_name = clean_name
            self.caregiver_email = clean_email
            self.caregiver_phone = clean_phone
            self.patient_id = pat_id
            self.patient_name = p_name
            self.patient_age = p_age
            self.patient_language = p_lang
            self.family_phone = f_phone
            self.caregiver_profile = {
                "caregiver_id": cg_id,
                "name": clean_name,
                "email": clean_email,
                "phone": clean_phone,
                "patient_id": pat_id,
                "patient_name": p_name,
                "has_password": True,
            }
            self.patient_profile = {
                "patient_id": pat_id,
                "name": p_name,
                "age": p_age,
                "language": p_lang,
                "family_phone": f_phone,
                "caregiver_id": cg_id,
                "caregiver_name": clean_name,
                "onboarding_completed": self.onboarding_completed,
            }
            if pair_changed:
                self._restart_watches()
                self._refresh_medications_once()
                self._refresh_family_members_once()
            self.state = "connected (1:1 synced %s)" % time.strftime("%H:%M:%S")
            return {"ok": True, "caregiver": dict(self.caregiver_profile), "patient": dict(self.patient_profile)}
        except Exception as exc:  # noqa: BLE001
            log.warning("Firebase register_caregiver failed: %s", exc)
            return {"ok": False, "error": "Firebase error: %s" % str(exc)[:80]}

    @staticmethod
    def _sha256_hex(val):
        return hashlib.sha256(str(val or "").encode("utf-8")).hexdigest()

    def create_password_reset(self, email, ttl_sec=900):
        """Creates a 6-digit verification code & clickable link token stored in Firestore (expires in 15 min)."""
        if not self.ok:
            return {"ok": False, "error": "Firebase database is not connected."}
        em = str(email or "").strip().lower()
        if not em:
            return {"ok": False, "error": "Enter your Caregiver Email address."}
        try:
            docs = list(_where_eq(self.db.collection("caregivers"), "email", em).limit(1).stream())
            if not docs:
                return {"ok": False, "error": "No caregiver registered with that email in Firebase DB."}
            cg_id = docs[0].id
            doc = docs[0].to_dict() or {}
            code = "%06d" % secrets.randbelow(1_000_000)
            token = secrets.token_urlsafe(24)
            code_sha = self._sha256_hex(code)
            tok_sha = self._sha256_hex(token)
            exp = int(time.time()) + int(ttl_sec)
            ts = self._fs.SERVER_TIMESTAMP
            self._caregiver(cg_id).set({
                "reset_code_sha": code_sha,
                "reset_token_sha": tok_sha,
                "reset_expires_at": exp,
                "reset_used": False,
                "reset_requested_at": ts,
            }, merge=True)
            self._caregiver(cg_id).collection("password_resets").document(tok_sha[:16]).set({
                "caregiver_id": cg_id,
                "email": em,
                "token_sha": tok_sha,
                "code_sha": code_sha,
                "expires_at": exp,
                "used": False,
                "created_at": ts,
            })
            return {
                "ok": True,
                "caregiver_id": cg_id,
                "name": str(doc.get("name") or "Caregiver"),
                "email": em,
                "code": code,
                "token": token,
                "expires_at": exp,
            }
        except Exception as exc:  # noqa: BLE001
            log.warning("create_password_reset failed: %s", exc)
            return {"ok": False, "error": "Firebase error: %s" % str(exc)[:80]}

    def lookup_reset_token(self, token):
        """Looks up a pending password reset token from Firestore without consuming it."""
        if not self.ok or not token:
            return {"ok": False, "error": "Invalid reset link."}
        tok_sha = self._sha256_hex(str(token).strip())
        try:
            docs = list(_where_eq(self.db.collection("caregivers"), "reset_token_sha", tok_sha).limit(1).stream())
            if not docs:
                return {"ok": False, "error": "Reset link not found in Firebase DB."}
            doc = docs[0].to_dict() or {}
            if doc.get("reset_used"):
                return {"ok": False, "error": "This reset link has already been used."}
            if int(doc.get("reset_expires_at", 0)) < int(time.time()):
                return {"ok": False, "error": "This reset link has expired. Request a new one."}
            return {"ok": True, "caregiver_id": docs[0].id, "email": str(doc.get("email") or ""), "name": str(doc.get("name") or "Caregiver")}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": "Firebase error: %s" % str(exc)[:80]}

    def confirm_password_reset(self, new_salt, new_iters, new_hash, email="", code="", token=""):
        """Verifies code OR reset token against Firestore & updates caregiver auth credentials."""
        if not self.ok:
            return {"ok": False, "error": "Firebase database is not connected."}
        em = str(email or "").strip().lower()
        code_clean = str(code or "").strip()
        tok_clean = str(token or "").strip()
        try:
            cg_id = doc = None
            if tok_clean:
                tok_sha = self._sha256_hex(tok_clean)
                docs = list(_where_eq(self.db.collection("caregivers"), "reset_token_sha", tok_sha).limit(1).stream())
                if docs:
                    cg_id, doc = docs[0].id, docs[0].to_dict() or {}
            elif em:
                docs = list(_where_eq(self.db.collection("caregivers"), "email", em).limit(1).stream())
                if docs:
                    cg_id, doc = docs[0].id, docs[0].to_dict() or {}
            if not doc:
                return {"ok": False, "error": "Reset request not found for that email/link."}
            if doc.get("reset_used"):
                return {"ok": False, "error": "This reset code/link has already been used."}
            if int(doc.get("reset_expires_at", 0)) < int(time.time()):
                return {"ok": False, "error": "Reset code/link expired. Request a new one."}

            valid = False
            if tok_clean and doc.get("reset_token_sha"):
                valid = hmac.compare_digest(self._sha256_hex(tok_clean), str(doc["reset_token_sha"]))
            elif code_clean and doc.get("reset_code_sha"):
                valid = hmac.compare_digest(self._sha256_hex(code_clean), str(doc["reset_code_sha"]))
            if not valid:
                return {"ok": False, "error": "Invalid verification code or link."}

            ts = self._fs.SERVER_TIMESTAMP
            self._caregiver(cg_id).set({
                "auth_salt": new_salt,
                "auth_iterations": int(new_iters),
                "auth_hash": new_hash,
                "auth_updated_at": ts,
                "reset_used": True,
                "reset_completed_at": ts,
            }, merge=True)
            if doc.get("reset_token_sha"):
                self._caregiver(cg_id).collection("password_resets").document(str(doc["reset_token_sha"])[:16]).set(
                    {"used": True, "completed_at": ts}, merge=True
                )
            self.caregiver_profile["has_password"] = True
            return {"ok": True, "caregiver_id": cg_id, "email": str(doc.get("email") or em), "name": str(doc.get("name") or "")}
        except Exception as exc:  # noqa: BLE001
            log.warning("confirm_password_reset failed: %s", exc)
            return {"ok": False, "error": "Firebase error: %s" % str(exc)[:80]}

    def verify_caregiver(self, identifier, secret, digest_fn, require_email=True, sync_on_match=True):
        """Verifies caregiver credentials directly against Firestore `caregivers` collection.
        When require_email=True, requires non-empty email matching the Firestore Caregiver record.
        When sync_on_match=False, leaves active store pair/watchers untouched until caller approves switch.
        Returns (status, profile_or_none) where status in ('ok', 'no_account', 'wrong', 'error')."""
        if not self.ok:
            return ("error", None)
        ident_low = str(identifier or "").strip().lower()
        sec = str(secret or "")
        if not sec or (require_email and not ident_low):
            return ("wrong", None)
        try:
            cg_id, doc = self._find_caregiver_doc(ident_low, raise_on_error=True)
            if not doc or not doc.get("auth_hash") or not doc.get("auth_salt"):
                return ("no_account", {"caregiver_id": cg_id or self.caregiver_id} if doc else None)
            doc_email = str(doc.get("email") or "").strip().lower()
            if require_email:
                if not doc_email or ident_low != doc_email:
                    return ("wrong", None)
            elif ident_low and ident_low not in (str(cg_id or "").lower(), doc_email):
                return ("wrong", None)
            salt = bytes.fromhex(str(doc["auth_salt"]))
            iters = int(doc.get("auth_iterations", 200_000))
            want = digest_fn(sec, salt, iters)
            if hmac.compare_digest(want.encode("ascii"), str(doc["auth_hash"]).encode("ascii", "ignore")):
                pat_id = str(doc.get("patient_id") or self.patient_id)
                prof = {
                    "caregiver_id": cg_id,
                    "name": str(doc.get("name") or self.caregiver_name),
                    "email": str(doc.get("email") or ""),
                    "phone": str(doc.get("phone") or ""),
                    "patient_id": pat_id,
                    "patient_name": str(doc.get("patient_name") or self.patient_name),
                    "has_password": True,
                }
                if sync_on_match:
                    pair_changed = (cg_id != self.caregiver_id or pat_id != self.patient_id)
                    self.caregiver_id = prof["caregiver_id"]
                    self.caregiver_name = prof["name"]
                    self.caregiver_email = prof["email"]
                    self.caregiver_phone = prof["phone"]
                    self.caregiver_profile = prof
                    if pair_changed:
                        self.sync_active_pair(cg_id, pat_id)
                    else:
                        self._queue(lambda i=cg_id: self._caregiver(i).set({"last_login_at": self._fs.SERVER_TIMESTAMP}, merge=True))
                return ("ok", prof)
            return ("wrong", None)
        except Exception as exc:  # noqa: BLE001
            log.warning("Firebase verify_caregiver error: %s", exc)
            return ("error", None)

    def update_caregiver_password(self, auth_salt, auth_iterations, auth_hash, caregiver_id=None):
        """Updates caregiver auth hash in Firestore database."""
        if not self.ok:
            return False
        cg_id = caregiver_id or self.caregiver_id
        try:
            self._caregiver(cg_id).set({
                "auth_salt": auth_salt,
                "auth_iterations": int(auth_iterations),
                "auth_hash": auth_hash,
                "auth_updated_at": self._fs.SERVER_TIMESTAMP,
            }, merge=True)
            self.caregiver_profile["has_password"] = True
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("Firebase update_caregiver_password failed: %s", exc)
            return False

    # ---------------------------------------------------------------- EYE CALIBRATION
    def log_calibration(self, kind, details):
        """kind: 'full', 'recentre' or 'accuracy_check'. Updates both patients/<id>/calibration/current and patient.calibration_profile."""
        fs = self._fs
        if not self.ok:
            return
        common = {k: details[k] for k in ("frame_size", "camera", "clahe", "brightness", "light_gamma", "offset")
                  if k in details}

        def write():
            data = dict(common)
            data.update(last_event=kind, updated_at=fs.SERVER_TIMESTAMP, events_total=fs.Increment(1))
            profile_snap = dict(common)
            profile_snap.update(last_event=kind, updated_epoch=int(time.time()))
            if kind == "full":
                data.update(calibrated_at=fs.SERVER_TIMESTAMP, full_calibration_count=fs.Increment(1),
                            model=details.get("model"), typical_error_pct=details.get("typical_error_pct"),
                            points=details.get("points"), samples=details.get("samples"),
                            poor=details.get("poor"), accuracy_check=None, recentred_at=None)
                profile_snap.update(model=details.get("model"), typical_error_pct=details.get("typical_error_pct"),
                                    points=details.get("points"), samples=details.get("samples"),
                                    poor=bool(details.get("poor")))
            elif kind == "recentre":
                data.update(recentred_at=fs.SERVER_TIMESTAMP, recentre_count=fs.Increment(1))
            elif kind == "accuracy_check":
                chk = {k: details.get(k) for k in ("mean_error_pct", "worst_error_pct", "final_error_pct",
                                                   "result", "shift_corrected", "noisy_dots")}
                data.update(accuracy_check=chk, checked_at=fs.SERVER_TIMESTAMP)
                profile_snap["accuracy_check"] = chk
            self._patient().collection("calibration").document("current").set(data, merge=True)
            self._patient().set({"calibration_profile": profile_snap, "last_seen": fs.SERVER_TIMESTAMP}, merge=True)
        self._queue(write)

    def set_calibration_window(self, w, h):
        """The window size the calibration was made at."""
        def write():
            self._patient().collection("calibration").document("current").set({"window_size": [int(w), int(h)]}, merge=True)
            self._patient().set({"calibration_profile": {"window_size": [int(w), int(h)]}}, merge=True)
        self._queue(write)

    def sync_active_pair(self, cg_id, pat_id=None):
        """Synchronize FirebaseStore runtime state & watchers to the single 1:1 Caregiver <-> Patient pair."""
        if not self.ok:
            return
        try:
            cg_snap = self.db.collection("caregivers").document(cg_id).get()
            cg_doc = cg_snap.to_dict() or {}
            linked_pat_id = str(pat_id or cg_doc.get("patient_id") or self.patient_id or "patient_1")
            self.caregiver_id = cg_id
            if cg_doc.get("name"):
                self.caregiver_name = str(cg_doc["name"])
            if cg_doc.get("email") is not None:
                self.caregiver_email = str(cg_doc.get("email") or "")
            if cg_doc.get("phone") is not None:
                self.caregiver_phone = str(cg_doc.get("phone") or "")
            self.patient_id = linked_pat_id

            p_snap = self.db.collection("patients").document(linked_pat_id).get()
            p_doc = p_snap.to_dict() or {}
            if p_doc:
                self.patient_name = str(p_doc.get("name") or cg_doc.get("patient_name") or self.patient_name)
                if p_doc.get("age") is not None:
                    try:
                        self.patient_age = int(p_doc.get("age", 0))
                    except (TypeError, ValueError):
                        pass
                if p_doc.get("language"):
                    self.patient_language = str(p_doc["language"])
                if p_doc.get("family_phone") is not None:
                    self.family_phone = str(p_doc.get("family_phone") or self.caregiver_phone or "")
                if "onboarding_completed" in p_doc:
                    self.onboarding_completed = bool(p_doc["onboarding_completed"])
            elif cg_doc.get("patient_name"):
                self.patient_name = str(cg_doc["patient_name"])

            self.caregiver_profile = {
                "caregiver_id": cg_id,
                "name": self.caregiver_name,
                "email": self.caregiver_email,
                "phone": self.caregiver_phone,
                "patient_id": linked_pat_id,
                "patient_name": self.patient_name,
                "has_password": bool(cg_doc.get("auth_hash") and cg_doc.get("auth_salt")),
            }
            self.patient_profile = {
                "patient_id": linked_pat_id,
                "name": self.patient_name,
                "age": self.patient_age,
                "language": self.patient_language,
                "family_phone": self.family_phone,
                "caregiver_id": cg_id,
                "caregiver_name": self.caregiver_name,
                "onboarding_completed": self.onboarding_completed,
            }
            self._caregiver(cg_id).set({"last_login_at": self._fs.SERVER_TIMESTAMP}, merge=True)
            self._restart_watches()
            self._refresh_medications_once()
            self._refresh_family_members_once()
        except Exception as exc:  # noqa: BLE001
            log.warning("sync_active_pair warning: %s", exc)

    def ensure_temp_account(self, email, name, phone, auth_salt, auth_iterations, auth_hash,
                            caregiver_id="caregiver_temp", patient_id="patient_temp",
                            patient_name="Demo Patient", patient_age=25, patient_language="English"):
        """Idempotently ensure a temporary 1:1 Caregiver <-> Patient account exists in Firestore for easy access."""
        if not self.ok:
            return False
        em = str(email or "").strip().lower()
        if not em:
            return False
        try:
            existing = list(_where_eq(self.db.collection("caregivers"), "email", em).limit(1).stream())
            if existing:
                doc = existing[0].to_dict() or {}
                if doc.get("auth_hash") and doc.get("auth_salt"):
                    return True
                caregiver_id = existing[0].id
                patient_id = str(doc.get("patient_id") or patient_id)
            ts = self._fs.SERVER_TIMESTAMP
            clean_phone = str(phone or "").strip()
            self.db.collection("caregivers").document(caregiver_id).set({
                "caregiver_id": caregiver_id,
                "name": str(name or "Temp Caregiver").strip(),
                "email": em,
                "phone": clean_phone,
                "patient_id": patient_id,
                "patient_name": str(patient_name or "Demo Patient").strip(),
                "patient_ids": self._fs.DELETE_FIELD,
                "max_patients": 1,
                "auth_salt": auth_salt,
                "auth_iterations": int(auth_iterations),
                "auth_hash": auth_hash,
                "is_temp_account": True,
                "auth_updated_at": ts,
            }, merge=True)
            p_ref = self.db.collection("patients").document(patient_id)
            p_doc = {
                "patient_id": patient_id,
                "name": str(patient_name or "Demo Patient").strip(),
                "age": int(patient_age or 25),
                "language": str(patient_language or "English"),
                "family_phone": clean_phone,
                "caregiver_id": caregiver_id,
                "caregiver_name": str(name or "Temp Caregiver").strip(),
                "caregiver_email": em,
                "onboarding_completed": True,
                "is_temp_account": True,
                "last_seen": ts,
            }
            if not p_ref.get().exists:
                p_doc["created_at"] = ts
            p_ref.set(p_doc, merge=True)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("ensure_temp_account warning: %s", exc)
            return False

    def _restart_watches(self):
        for attr in ("_watch_cg", "_watch_pat", "_watch_fam"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.unsubscribe()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
        with self._notif_lock:
            self._seen_remote_notifs.clear()
        self._start_notif_watch()
        self._start_pair_watch()
        self._start_family_watch()

    def upsert_medication_local(self, rec):
        if not isinstance(rec, dict) or not rec.get("id"):
            return
        mid = str(rec["id"])
        clean = dict(rec)
        with self._med_lock:
            self._deleted_med_ids.discard(mid)
            self.medications = [m for m in self.medications if m.get("id") != mid] + [clean]

    def remove_medication_local(self, med_id):
        mid = str(med_id or "")
        if not mid:
            return
        with self._med_lock:
            self._deleted_med_ids.add(mid)
            self.medications = [m for m in self.medications if m.get("id") != mid]
            self._reminded = {k for k in self._reminded if k[0] != mid}

    def _refresh_medications_once(self):
        if not self.ok:
            return
        try:
            docs = self._patient().collection("medication_schedule").stream()
            meds = []
            with self._med_lock:
                deleted = set(self._deleted_med_ids)
            for d in docs:
                if d.id in deleted:
                    continue
                m = d.to_dict() or {}
                m["id"] = d.id
                m.setdefault("med_id", d.id)
                m.setdefault("patient_id", self.patient_id)
                if not m.get("medicine") and m.get("med_name"):
                    m["medicine"] = m["med_name"]
                if not m.get("times") and m.get("time"):
                    m["times"] = [m["time"]]
                meds.append(m)
            with self._med_lock:
                deleted_now = set(self._deleted_med_ids)
                self.medications = [m for m in meds if m.get("id") not in deleted_now]
        except Exception as exc:  # noqa: BLE001
            log.debug("refresh medications warning: %s", exc)

    def _start_pair_watch(self):
        """Real-time Firestore sync listener for the paired Patient document."""
        if not self.ok:
            return
        try:
            def _on_pat_snap(docs, _changes, _read_time):
                for d in docs:
                    if d.id != self.patient_id:
                        continue
                    data = d.to_dict() or {}
                    if not data:
                        continue
                    if data.get("name"):
                        self.patient_name = str(data["name"])
                    if data.get("age") is not None:
                        try:
                            self.patient_age = int(data.get("age", 0))
                        except (TypeError, ValueError):
                            pass
                    if data.get("language"):
                        self.patient_language = str(data["language"])
                    if data.get("family_phone") is not None:
                        self.family_phone = str(data["family_phone"])
                    if data.get("caregiver_name"):
                        self.caregiver_name = str(data["caregiver_name"])
                        self.caregiver_profile["name"] = self.caregiver_name
                    self.patient_profile = {
                        "patient_id": self.patient_id,
                        "name": self.patient_name,
                        "age": self.patient_age,
                        "language": self.patient_language,
                        "family_phone": self.family_phone,
                        "caregiver_id": self.caregiver_id,
                        "caregiver_name": self.caregiver_name,
                        "onboarding_completed": bool(data.get("onboarding_completed", self.onboarding_completed)),
                        "devices": dict(data.get("devices") or {}),
                    }
                    if callable(self.on_pair_update):
                        try:
                            self.on_pair_update(dict(self.patient_profile), dict(self.caregiver_profile))
                        except Exception:  # noqa: BLE001
                            pass

            self._watch_pat = self._patient().on_snapshot(_on_pat_snap)
        except Exception as exc:  # noqa: BLE001
            log.debug("Firestore pair watch disabled: %s", exc)

    # ---------------------------------------------------------------- FAMILY MEMBERS (PATIENT CALL CONTACTS)
    def _parse_family_docs(self, docs):
        fams = []
        for d in docs:
            m = d.to_dict() or {}
            m["id"] = d.id
            m.setdefault("member_id", d.id)
            m.setdefault("patient_id", self.patient_id)
            m["name"] = str(m.get("name") or "").strip()
            m["relation"] = str(m.get("relation") or "Family").strip()
            m["phone"] = str(m.get("phone") or "").strip()
            m["active"] = bool(m.get("active", True))
            if m["name"] and m["phone"]:
                fams.append(m)
        fams.sort(key=lambda x: (x.get("created_epoch", 0), x["name"].lower()))
        return fams

    def _refresh_family_members_once(self):
        if not self.ok:
            return
        try:
            fams = self._parse_family_docs(self._patient().collection("family_members").stream())
            with self._fam_lock:
                self.family_members = fams
        except Exception as exc:  # noqa: BLE001
            log.debug("refresh family members warning: %s", exc)

    def _start_family_watch(self):
        if not self.ok:
            return
        try:
            def _on_fam_snap(docs, _changes, _read_time):
                fams = self._parse_family_docs(docs)
                with self._fam_lock:
                    self.family_members = fams
                if callable(self.on_pair_update):
                    try:
                        self.on_pair_update(dict(self.patient_profile), dict(self.caregiver_profile))
                    except Exception:  # noqa: BLE001
                        pass

            self._watch_fam = self._patient().collection("family_members").on_snapshot(_on_fam_snap)
        except Exception as exc:  # noqa: BLE001
            log.debug("Firestore family watch disabled: %s", exc)

    def upsert_family_member(self, member_id, name, phone, relation="Family", active=True):
        rec = {
            "id": str(member_id),
            "member_id": str(member_id),
            "patient_id": self.patient_id,
            "caregiver_id": self.caregiver_id,
            "name": str(name).strip(),
            "relation": str(relation or "Family").strip(),
            "phone": str(phone).strip(),
            "active": bool(active),
            "created_epoch": int(time.time()),
        }
        with self._fam_lock:
            self.family_members = [m for m in self.family_members if m.get("id") != rec["id"]] + [rec]
        if self.ok:
            self._queue(lambda r=dict(rec): self._patient().collection("family_members").document(r["id"]).set(r, merge=True))
        return rec

    def update_call_request(self, call_id, status, sid="", error="", handled=False):
        cid = str(call_id or "").strip()
        if not cid or not self.ok:
            return
        upd = {
            "status": str(status or "updated"),
            "handled": bool(handled),
            "updated_at": self._fs.SERVER_TIMESTAMP,
        }
        if sid:
            upd["twilio_sid"] = str(sid)
        if error:
            upd["error"] = str(error)[:160]
        self._queue(lambda i=cid, u=upd: self._patient().collection("call_requests").document(i).set(u, merge=True))

    def delete_family_member(self, member_id):
        mid = str(member_id)
        with self._fam_lock:
            self.family_members = [m for m in self.family_members if m.get("id") != mid]
        if self.ok:
            self._queue(lambda i=mid: self._patient().collection("family_members").document(i).delete())
        return True

    # ---------------------------------------------------------------- SELECTION NOTIFICATIONS -> CAREGIVER
    def _start_notif_watch(self):
        """Subscribes to caregiver's unread notifications in Firestore so remote notifications surface live."""
        if not self.ok:
            return
        try:
            q = _where_eq(self._caregiver().collection("notifications"), "read", False)

            def _on_snap(docs, changes, _read_time):
                for ch in changes:
                    if getattr(ch.type, "name", "") not in ("ADDED", "MODIFIED"):
                        continue
                    d = ch.document.to_dict() or {}
                    nid = str(d.get("notif_id") or ch.document.id)
                    with self._notif_lock:
                        already = nid in self._seen_remote_notifs
                        self._seen_remote_notifs.add(nid)
                    if not already and callable(self.on_remote_notification):
                        try:
                            self.on_remote_notification(d)
                        except Exception:  # noqa: BLE001
                            pass

            self._watch_cg = q.on_snapshot(_on_snap)
        except Exception as exc:  # noqa: BLE001
            log.debug("Firestore notification watch disabled: %s", exc)

    def log_notification(self, notif_id, message, category="", source="eyes", urgent=False, is_call=False, target_phone="", target_name=""):
        """Sends EVERY patient option selection (including Call Family & regular messages) to Firebase Firestore."""
        if not self.ok:
            return None
        nid = str(notif_id or ("notif_%d_%d" % (int(time.time() * 1000), self.notif_sent_count + 1)))
        with self._notif_lock:
            self._seen_remote_notifs.add(nid)
        cg_id = self.caregiver_id
        fs = self._fs
        ts_int = int(time.time())
        phone = str(target_phone or self.family_phone or self.caregiver_phone or "")
        ev_type = "sos" if urgent else ("call_family" if is_call else "selection")
        doc = {
            "notif_id": nid,
            "patient_id": self.patient_id,
            "patient_name": self.patient_name,
            "caregiver_id": cg_id,
            "message": str(message),
            "category": str(category or "Selection"),
            "source": str(source or "eyes"),
            "event_type": ev_type,
            "is_call": bool(is_call),
            "target_phone": phone,
            "target_name": str(target_name or ""),
            "urgent": bool(urgent),
            "status": "unread",
            "read": False,
            "timestamp": ts_int,
            "created_at": fs.SERVER_TIMESTAMP,
        }

        def write():
            try:
                batch = self.db.batch()
                batch.set(self._patient().collection("notifications").document(nid), doc)
                batch.set(self._caregiver(cg_id).collection("notifications").document(nid), doc)
                if is_call:
                    batch.set(self._patient().collection("call_requests").document(nid), {
                        "call_id": nid,
                        "patient_id": self.patient_id,
                        "patient_name": self.patient_name,
                        "caregiver_id": cg_id,
                        "target_name": str(target_name or ""),
                        "target_phone": phone,
                        "message": str(message),
                        "status": "dialing",
                        "handled": False,
                        "timestamp": ts_int,
                        "created_at": fs.SERVER_TIMESTAMP,
                    })
                batch.set(self._patient(), {"last_seen": fs.SERVER_TIMESTAMP, "last_selection": str(message)}, merge=True)
                batch.commit()
                with self._notif_lock:
                    self.notif_sent_count += 1
                    self.last_notif_id = nid
                    self.last_notif_error = ""
            except Exception as exc:  # noqa: BLE001
                with self._notif_lock:
                    self.last_notif_error = str(exc)[:80]
                raise

        self._queue(write)
        return nid

    def acknowledge_notifications(self, by="caregiver"):
        """Marks unread selection notifications in Firebase as read by caregiver."""
        if not self.ok:
            return
        cg_id = self.caregiver_id
        fs = self._fs

        def write():
            batch = self.db.batch()
            n = 0
            for d in _where_eq(self._patient().collection("notifications"), "read", False).stream():
                batch.update(d.reference, {"read": True, "status": "read",
                                           "acknowledged_by": by, "acknowledged_at": fs.SERVER_TIMESTAMP})
                n += 1
            for d in _where_eq(self._caregiver(cg_id).collection("notifications"), "read", False).stream():
                batch.update(d.reference, {"read": True, "status": "read",
                                           "acknowledged_by": by, "acknowledged_at": fs.SERVER_TIMESTAMP})
                n += 1
            if n:
                batch.commit()
            with self._notif_lock:
                self.notif_acked_count += n

        self._queue(write)

    # ---------------------------------------------------------------- ALL PATIENT OPERATIONS LOG
    def log_patient_operation(self, op_type, detail, source="eyes", extra=None):
        """Stores EVERY operation performed by the patient in Firebase Firestore (`patients/<id>/patient_operations`)."""
        if not self.ok:
            return None
        op_id = "op_%d_%s" % (int(time.time() * 1000), secrets.token_hex(3))
        ts_int = int(time.time())
        doc = {
            "op_id": op_id,
            "patient_id": self.patient_id,
            "patient_name": self.patient_name,
            "caregiver_id": self.caregiver_id,
            "caregiver_name": self.caregiver_name,
            "operation_type": str(op_type),
            "detail": str(detail),
            "source": str(source or "eyes"),
            "timestamp": ts_int,
            "created_at": self._fs.SERVER_TIMESTAMP,
        }
        if isinstance(extra, dict):
            for k, v in extra.items():
                if k not in doc and v is not None:
                    doc[k] = v

        def write():
            batch = self.db.batch()
            batch.set(self._patient().collection("patient_operations").document(op_id), doc)
            batch.set(self._patient(), {
                "last_seen": self._fs.SERVER_TIMESTAMP,
                "last_operation": str(detail),
                "last_operation_type": str(op_type),
            }, merge=True)
            batch.commit()
            with self._notif_lock:
                self.ops_logged_count += 1

        self._queue(write)
        return op_id

    def get_patient_operations(self, limit=40):
        """Fetches recent patient operations directly from Firestore `patients/<id>/patient_operations`."""
        if not self.ok:
            return []
        try:
            docs = list(
                self._patient().collection("patient_operations")
                .order_by("timestamp", direction=self._fs.Query.DESCENDING)
                .limit(int(limit))
                .stream()
            )
            out = []
            for d in docs:
                item = d.to_dict() or {}
                item.pop("created_at", None)
                item.setdefault("op_id", d.id)
                out.append(item)
            return out
        except Exception as exc:  # noqa: BLE001
            log.debug("get_patient_operations warning: %s", exc)
            return []

    # ---------------------------------------------------------------- APPLIANCE CONTROL LOG
    def log_appliance(self, device, on, issued_by="patient"):
        cmd = "ON" if on else "OFF"
        def write():
            ref = self._patient().collection("appliance_logs").document()
            ref.set({
                "log_id": ref.id,
                "patient_id": self.patient_id,
                "appliance": device,
                "device": device,
                "command": cmd,
                "command_source": issued_by,
                "issued_by": issued_by,
                "timestamp": int(time.time()),
                "created_at": self._fs.SERVER_TIMESTAMP,
            })
            self._patient().set({"devices": {device: bool(on)}, "last_seen": self._fs.SERVER_TIMESTAMP}, merge=True)
        self._queue(write)

    # ---------------------------------------------------------------- SOS ALERT LOG
    def log_sos(self, message, category="", source="eyes"):
        """Creates an ACTIVE alert matching SOS Alert Log (alert_id, patient_id, timestamp, status)."""
        def write():
            ref = self._patient().collection("sos_alerts").document()
            ref.set({
                "alert_id": ref.id,
                "patient_id": self.patient_id,
                "timestamp": int(time.time()),
                "created_at": self._fs.SERVER_TIMESTAMP,
                "status": "active",
                "message": message,
                "category": category,
                "source": source,
                "acknowledged_at": None,
                "acknowledged_by": None,
            })
            self._open_sos = ref.id
        self._queue(write)

    def acknowledge_sos(self, by="caregiver"):
        """Marks ACTIVE SOS alerts and unread notifications as acknowledged."""
        def write():
            batch = self.db.batch()
            n = 0
            for d in _where_eq(self._patient().collection("sos_alerts"), "status", "active").stream():
                batch.update(d.reference, {"status": "acknowledged", "acknowledged_by": by,
                                           "acknowledged_at": self._fs.SERVER_TIMESTAMP})
                n += 1
            if n:
                batch.commit()
            self._open_sos = None
        self._queue(write)
        self.acknowledge_notifications(by=by)

    # ---------------------------------------------------------------- MEDICATION SCHEDULE
    def _med_poll(self):
        """Reads active medication schedules every 60 s from Firestore."""
        while True:
            try:
                docs = self._patient().collection("medication_schedule").stream()
                meds = []
                with self._med_lock:
                    deleted = set(self._deleted_med_ids)
                for d in docs:
                    if d.id in deleted:
                        continue
                    m = d.to_dict() or {}
                    m["id"] = d.id
                    m.setdefault("med_id", d.id)
                    m.setdefault("patient_id", self.patient_id)
                    if not m.get("medicine") and m.get("med_name"):
                        m["medicine"] = m["med_name"]
                    if not m.get("times") and m.get("time"):
                        m["times"] = [m["time"]]
                    meds.append(m)
                with self._med_lock:
                    deleted_now = set(self._deleted_med_ids)
                    self.medications = [m for m in meds if m.get("id") not in deleted_now]
            except Exception as exc:  # noqa: BLE001
                log.debug("medication poll failed: %s", exc)
            time.sleep(60)

    @staticmethod
    def _parse_hhmm(time_str):
        s = str(time_str or "").strip().upper()
        is_pm = s.endswith("PM")
        is_am = s.endswith("AM")
        if is_pm or is_am:
            s = s[:-2].strip()
        parts = s.split(":")
        if len(parts) < 2:
            return None
        try:
            hh, mm = int(parts[0]), int(parts[1])
        except ValueError:
            return None
        if is_pm and hh < 12:
            hh += 12
        elif is_am and hh == 12:
            hh = 0
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            return None
        return hh * 60 + mm

    def due_medications(self, now=None, window_min=1):
        """Medicines whose time (HH:MM) is now (within window_min minutes) and not yet reminded today."""
        now = now or time.localtime()
        today, cur = time.strftime("%Y-%m-%d", now), now.tm_hour * 60 + now.tm_min
        out = []
        with self._med_lock:
            meds = list(self.medications)
        for m in meds:
            if not m.get("active", True):
                continue
            for t in m.get("times", []) or []:
                target = self._parse_hhmm(t)
                if target is None:
                    continue
                key = "%s %s" % (today, t)
                if 0 <= cur - target <= window_min and (m["id"], key) not in self._reminded and m.get("last_reminded") != key:
                    self._reminded.add((m["id"], key))
                    m["last_reminded"] = key
                    out.append(m)
                    self._queue(lambda i=m["id"], k=key: self._patient().collection("medication_schedule")
                                .document(i).set({"last_reminded": k}, merge=True))
        return out

    def describe(self):
        return "Firebase: %s" % self.state
