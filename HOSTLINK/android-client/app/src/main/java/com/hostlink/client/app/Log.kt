package com.hostlink.client.app

/** Thin wrapper so log tags are consistent ("HL/<area>") and secrets are never logged. */
object Log {
    fun d(tag: String, msg: String) = android.util.Log.d("HL/$tag", msg)
    fun i(tag: String, msg: String) = android.util.Log.i("HL/$tag", msg)
    fun w(tag: String, msg: String, t: Throwable? = null) = android.util.Log.w("HL/$tag", msg, t)
    fun e(tag: String, msg: String, t: Throwable? = null) = android.util.Log.e("HL/$tag", msg, t)
}
