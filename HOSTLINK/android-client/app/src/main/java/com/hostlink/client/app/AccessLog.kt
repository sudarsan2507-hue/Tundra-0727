package com.hostlink.client.app

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** Local, owner-visible history of every remote access event (kept on the phone). */
class AccessLog(context: Context) {
    private val file = File(context.filesDir, "access_history.json")
    private val lock = Any()
    private val listeners = mutableListOf<() -> Unit>()

    data class Entry(val ts: Long, val event: String, val detail: String)

    fun add(event: String, detail: String = "") {
        synchronized(lock) {
            val arr = read()
            arr.put(JSONObject().put("ts", System.currentTimeMillis()).put("event", event).put("detail", detail))
            val trimmed = JSONArray()
            val start = maxOf(0, arr.length() - MAX)
            for (i in start until arr.length()) trimmed.put(arr.get(i))
            file.writeText(trimmed.toString())
        }
        Log.i("access", "$event $detail")
        listeners.toList().forEach { it() }
    }

    fun entries(): List<Entry> = synchronized(lock) {
        val arr = read()
        (arr.length() - 1 downTo 0).map {
            val o = arr.getJSONObject(it)
            Entry(o.getLong("ts"), o.getString("event"), o.optString("detail"))
        }
    }

    fun addListener(l: () -> Unit) { listeners += l }
    fun removeListener(l: () -> Unit) { listeners -= l }

    private fun read(): JSONArray = try {
        if (file.exists()) JSONArray(file.readText()) else JSONArray()
    } catch (e: Exception) {
        JSONArray()
    }

    companion object { private const val MAX = 500 }
}
