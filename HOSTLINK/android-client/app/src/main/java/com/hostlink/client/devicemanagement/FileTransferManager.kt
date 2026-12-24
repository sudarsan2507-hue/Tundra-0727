package com.hostlink.client.devicemanagement

import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import com.hostlink.client.app.HostLinkApp
import com.hostlink.client.app.Log
import com.hostlink.client.app.Notifications
import com.hostlink.client.ui.FilePickActivity
import okhttp3.Call
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okio.BufferedSink
import org.json.JSONObject
import java.io.File
import java.net.URLEncoder
import java.security.MessageDigest
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * File assistance. Bytes go over HTTPS using a one-time transfer token that arrived in an
 * authenticated HLP message; integrity is checked with SHA-256 on both ends.
 *  - to_device: downloaded into the app's "received" folder (and copied to Downloads/HOSTLINK on Android 10+).
 *  - from_device: the owner picks the file in Android's system file picker (Storage Access Framework).
 */
class FileTransferManager(
    private val context: Context,
    private val serverUrl: () -> String?,
    private val report: (sessionId: String, transferId: String, state: String, progress: Long, error: String?) -> Unit,
) {
    private class Job(val sessionId: String, val payload: JSONObject) {
        @Volatile var cancelled = false
        @Volatile var call: Call? = null
    }

    // Typed as MutableMap: ConcurrentHashMap.keySet() returns KeySetView only on Android 7.0+.
    private val jobs: MutableMap<String, Job> = ConcurrentHashMap()
    private val received: MutableMap<String, File> = ConcurrentHashMap()
    private val exec = Executors.newFixedThreadPool(2)
    private val http = OkHttpClient.Builder().connectTimeout(20, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS).build()
    private val nm get() = context.getSystemService(NotificationManager::class.java)!!
    private val log get() = HostLinkApp.instance.accessLog

    fun onRequest(sessionId: String, p: JSONObject) {
        val id = p.getString("transfer_id")
        val job = Job(sessionId, p)
        jobs[id] = job
        when (p.optString("direction")) {
            "to_device" -> exec.execute { download(id, job) }
            "from_device" -> askOwnerToPick(id, p.optString("note"))
            else -> report(sessionId, id, "failed", 0, "unknown direction")
        }
    }

    fun cancel(id: String, fromHost: Boolean) {
        val job = jobs.remove(id) ?: return
        job.cancelled = true
        job.call?.cancel()
        nm.cancel(Notifications.ID_FILE_BASE + (id.hashCode() and 0xfff))
        if (!fromHost) report(job.sessionId, id, "cancelled", 0, "cancelled on phone")
        log.add("file.cancelled", "${job.payload.optString("filename")} (${if (fromHost) "host" else "owner"})")
    }

    fun cancelAll() = jobs.keys.toList().forEach { cancel(it, fromHost = true) }

    fun receivedFile(transferId: String): File? = received[transferId]

    private fun url(p: JSONObject): String = (serverUrl() ?: throw IllegalStateException("not paired")) + p.getString("url")

    private fun download(id: String, job: Job) {
        val p = job.payload
        val name = safeName(p.optString("filename", "file"))
        val size = p.optLong("size")
        val expected = p.optString("sha256")
        val target = File(ReceivedFileProvider.receivedDir(context), "${id.take(8)}_$name")
        val notifId = Notifications.ID_FILE_BASE + (id.hashCode() and 0xfff)
        log.add("file.receiving", "$name (${size} bytes)")
        try {
            val call = http.newCall(Request.Builder().url(url(p)).header("X-Transfer-Token", p.getString("token")).build())
            job.call = call
            call.execute().use { resp ->
                if (!resp.isSuccessful) throw IllegalStateException("HTTP ${resp.code}")
                val md = MessageDigest.getInstance("SHA-256")
                var done = 0L
                var lastReport = 0L
                resp.body!!.byteStream().use { input ->
                    target.outputStream().use { out ->
                        val buf = ByteArray(64 * 1024)
                        while (true) {
                            if (job.cancelled) throw InterruptedException("cancelled")
                            val n = input.read(buf)
                            if (n < 0) break
                            out.write(buf, 0, n); md.update(buf, 0, n); done += n
                            if (done - lastReport >= 256 * 1024) {
                                lastReport = done
                                report(job.sessionId, id, "transferring", done, null)
                                progressNotification(notifId, "Receiving $name", done, size)
                            }
                        }
                    }
                }
                val digest = md.digest().joinToString("") { "%02x".format(it) }
                if (!digest.equals(expected, ignoreCase = true)) throw SecurityException("SHA-256 mismatch")
                received[id] = target
                val publicCopy = copyToDownloads(target, name)
                report(job.sessionId, id, "completed", done, null)
                doneNotification(notifId, "Received $name", publicCopy ?: "app folder", target)
                log.add("file.received", "$name, sha256 verified")
            }
        } catch (e: Exception) {
            if (!target.delete()) Log.w(TAG, "could not delete partial file $target")
            if (!job.cancelled) {
                Log.w(TAG, "download $id failed", e)
                report(job.sessionId, id, "failed", 0, e.message?.take(200))
                nm.cancel(notifId)
                log.add("file.failed", "$name: ${e.message}")
            }
        } finally {
            jobs.remove(id)
        }
    }

    private fun askOwnerToPick(id: String, note: String) {
        val intent = Intent(context, FilePickActivity::class.java).putExtra(FilePickActivity.EXTRA_TRANSFER_ID, id)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val pi = PendingIntent.getActivity(context, id.hashCode(), intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        nm.notify(Notifications.ID_FILE_BASE + (id.hashCode() and 0xfff), Notifications.builder(context, HostLinkApp.CH_SESSION)
            .setContentTitle("Host asks you to choose a file")
            .setContentText(note.ifBlank { "Tap to pick a file to send. Nothing is sent unless you choose one." })
            .setContentIntent(pi).setAutoCancel(true).build())
        log.add("file.requested", note)
    }

    /** Called by FilePickActivity with the owner's choice (null = owner declined). */
    fun upload(id: String, uri: Uri?) {
        val job = jobs[id] ?: return
        if (uri == null) { cancel(id, fromHost = false); return }
        exec.execute {
            val cr = context.contentResolver
            var name = "file"
            var size = -1L
            cr.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use {
                if (it.moveToFirst()) { name = it.getString(0) ?: name; if (!it.isNull(1)) size = it.getLong(1) }
            }
            val notifId = Notifications.ID_FILE_BASE + (id.hashCode() and 0xfff)
            try {
                val max = job.payload.optLong("max_bytes", Long.MAX_VALUE)
                if (size > max) throw IllegalArgumentException("file larger than the server limit")
                // Pass 1: hash (lets the server verify integrity of what it receives).
                val md = MessageDigest.getInstance("SHA-256")
                cr.openInputStream(uri)!!.use { s -> val b = ByteArray(64 * 1024); while (true) { val n = s.read(b); if (n < 0) break; md.update(b, 0, n); if (job.cancelled) throw InterruptedException() } }
                val sha = md.digest().joinToString("") { "%02x".format(it) }
                log.add("file.sending", name)
                // Pass 2: stream upload with progress.
                val body = object : RequestBody() {
                    override fun contentType() = "application/octet-stream".toMediaType()
                    override fun contentLength() = size
                    override fun writeTo(sink: BufferedSink) {
                        var done = 0L; var last = 0L
                        cr.openInputStream(uri)!!.use { s ->
                            val b = ByteArray(64 * 1024)
                            while (true) {
                                if (job.cancelled) throw InterruptedException("cancelled")
                                val n = s.read(b); if (n < 0) break
                                sink.write(b, 0, n); done += n
                                if (done - last >= 256 * 1024) {
                                    last = done
                                    report(job.sessionId, id, "transferring", done, null)
                                    progressNotification(notifId, "Sending $name", done, size)
                                }
                            }
                        }
                    }
                }
                val req = Request.Builder().url(url(job.payload)).put(body)
                    .header("X-Transfer-Token", job.payload.getString("token"))
                    .header("X-Content-SHA256", sha)
                    .header("X-Filename", URLEncoder.encode(name, "UTF-8"))
                    .build()
                val call = http.newCall(req); job.call = call
                call.execute().use { if (!it.isSuccessful) throw IllegalStateException("server rejected upload: HTTP ${it.code}") }
                nm.cancel(notifId)
                log.add("file.sent", "$name, sha256 $sha")
            } catch (e: Exception) {
                if (!job.cancelled) {
                    Log.w(TAG, "upload $id failed", e)
                    report(job.sessionId, id, "failed", 0, e.message?.take(200))
                    log.add("file.failed", "$name: ${e.message}")
                }
                nm.cancel(notifId)
            } finally {
                jobs.remove(id)
            }
        }
    }

    private fun copyToDownloads(src: File, name: String): String? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return null
        return try {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/HOSTLINK")
            }
            val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return null
            context.contentResolver.openOutputStream(uri)!!.use { out -> src.inputStream().use { it.copyTo(out) } }
            "Downloads/HOSTLINK"
        } catch (e: Exception) {
            Log.w(TAG, "copy to Downloads failed", e); null
        }
    }

    private fun progressNotification(id: Int, title: String, done: Long, total: Long) {
        val pct = if (total > 0) (done * 100 / total).toInt() else 0
        nm.notify(id, Notifications.builder(context, HostLinkApp.CH_FILES).setContentTitle(title)
            .setProgress(100, pct, total <= 0).setOngoing(true).setOnlyAlertOnce(true).build())
    }

    private fun doneNotification(id: Int, title: String, where: String, f: File) {
        val view = Intent(Intent.ACTION_VIEW).setDataAndType(ReceivedFileProvider.uriFor(context, f), "*/*")
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        val pi = PendingIntent.getActivity(context, id, Intent.createChooser(view, title).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        nm.notify(id, Notifications.builder(context, HostLinkApp.CH_FILES).setContentTitle(title)
            .setContentText("Saved to $where · integrity verified").setContentIntent(pi).setAutoCancel(true).build())
    }

    companion object {
        private const val TAG = "files"
        fun safeName(n: String): String = n.substringAfterLast('/').replace(Regex("[\\\\:*?\"<>|\\x00-\\x1f]"), "_").trimStart('.').ifBlank { "file" }.take(120)
    }
}
