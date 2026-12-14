package com.etaac.caregiver

import org.json.JSONObject
import java.io.BufferedReader
import java.io.EOFException
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.ProtocolException
import java.net.URL

class AacApiClient {

    companion object {
        init {
            runCatching { System.setProperty("http.keepAlive", "false") }
        }
    }

    private fun normalizeBase(baseUrl: String): String {
        val raw = baseUrl.trim().trimEnd('/')
        if (raw.isEmpty()) return "http://10.0.2.2:5000"
        return if (raw.startsWith("http://") || raw.startsWith("https://")) raw else "http://$raw"
    }

    fun get(baseUrl: String, path: String): ApiReply {
        return request(baseUrl, path, "GET", null)
    }

    fun post(baseUrl: String, path: String, body: JSONObject? = null): ApiReply {
        return request(baseUrl, path, "POST", body ?: JSONObject())
    }

    fun patch(baseUrl: String, path: String, body: JSONObject? = null): ApiReply {
        return request(baseUrl, path, "PATCH", body)
    }

    fun delete(baseUrl: String, path: String): ApiReply {
        return request(baseUrl, path, "DELETE", null)
    }

    private fun request(baseUrl: String, path: String, method: String, body: JSONObject?): ApiReply {
        val maxAttempts = 4
        var lastReply = ApiReply(ok = false, message = "Connection failed")
        for (attempt in 0 until maxAttempts) {
            var conn: HttpURLConnection? = null
            try {
                val url = URL(normalizeBase(baseUrl) + path)
                conn = (url.openConnection() as HttpURLConnection).apply {
                    requestMethod = method
                    useCaches = false
                    connectTimeout = 5000
                    readTimeout = 10000
                    setRequestProperty("Accept", "application/json")
                    setRequestProperty("Accept-Encoding", "identity")
                    setRequestProperty("Connection", "close")
                    if (body != null) {
                        doOutput = true
                        setRequestProperty("Content-Type", "application/json; charset=utf-8")
                        OutputStreamWriter(outputStream, Charsets.UTF_8).use { it.write(body.toString()) }
                    }
                }
                val code = conn.responseCode
                val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
                val text = BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { it.readText() }
                val json = runCatching { JSONObject(text) }.getOrElse { JSONObject() }
                val ok = (code in 200..299) && json.optBoolean("ok", true)
                val msg = json.optString("error", json.optString("message", ""))
                return ApiReply(ok = ok, message = msg, json = json)
            } catch (e: Exception) {
                val msg = e.message ?: "Connection failed"
                lastReply = ApiReply(ok = false, message = msg)
                val retryable = method == "GET" ||
                    e is EOFException ||
                    e is ProtocolException ||
                    msg.contains("unexpected end of stream", ignoreCase = true)
                if (retryable && attempt + 1 < maxAttempts) {
                    runCatching { Thread.sleep(150L * (attempt + 1)) }
                } else {
                    return lastReply
                }
            } finally {
                conn?.disconnect()
            }
        }
        return lastReply
    }
}
