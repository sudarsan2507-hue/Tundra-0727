package com.hostlink.client.streaming

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.view.Surface
import org.webrtc.CapturerObserver
import org.webrtc.SurfaceTextureHelper
import org.webrtc.VideoCapturer
import org.webrtc.VideoFrame
import org.webrtc.VideoSink

/**
 * Screen capturer like libwebrtc's ScreenCapturerAndroid, with one difference: when the phone rotates,
 * the existing VirtualDisplay is resized (VirtualDisplay.resize) instead of being re-created.
 * Android 14+ stops the whole MediaProjection if a second VirtualDisplay is created, so this is the
 * only way to follow portrait <-> landscape without asking the owner for consent again.
 */
class RotatingScreenCapturer(
    private val projectionData: Intent,
    private val callback: MediaProjection.Callback,
) : VideoCapturer, VideoSink {
    private var helper: SurfaceTextureHelper? = null
    private var observer: CapturerObserver? = null
    private var context: Context? = null
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var surface: Surface? = null
    private var width = 0
    private var height = 0
    private var dpi = 1

    override fun initialize(helper: SurfaceTextureHelper, context: Context, observer: CapturerObserver) {
        this.helper = helper
        this.context = context.applicationContext
        this.observer = observer
        dpi = context.resources.displayMetrics.densityDpi
    }

    @Synchronized
    override fun startCapture(width: Int, height: Int, framerate: Int) {
        val ctx = context ?: throw IllegalStateException("not initialized")
        val h = helper ?: throw IllegalStateException("not initialized")
        this.width = width; this.height = height
        val mpm = ctx.getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val mp = mpm.getMediaProjection(Activity.RESULT_OK, projectionData)
            ?: throw IllegalStateException("screen capture permission is no longer valid")
        projection = mp
        // Android 14+ requires the callback to be registered before createVirtualDisplay.
        mp.registerCallback(callback, h.handler)
        h.setTextureSize(width, height)
        val s = Surface(h.surfaceTexture).also { surface = it }
        display = mp.createVirtualDisplay("HOSTLINK screen", width, height, dpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_PRESENTATION, s, null, h.handler)
        observer?.onCapturerStarted(true)
        h.startListening(this)
    }

    /** Follow a rotation (or size change) without re-creating the VirtualDisplay. */
    fun resize(newWidth: Int, newHeight: Int) {
        val h = helper ?: return
        h.handler.post {
            synchronized(this) {
                val d = display ?: return@post
                if (newWidth == width && newHeight == height) return@post
                width = newWidth; height = newHeight
                h.setTextureSize(newWidth, newHeight)
                d.resize(newWidth, newHeight, dpi)
            }
        }
    }

    @Synchronized
    override fun stopCapture() {
        val h = helper ?: return
        h.stopListening()
        observer?.onCapturerStopped()
        display?.release(); display = null
        surface?.release(); surface = null
        projection?.let { runCatching { it.unregisterCallback(callback) }; it.stop() }
        projection = null
    }

    override fun changeCaptureFormat(width: Int, height: Int, framerate: Int) = resize(width, height)

    override fun dispose() { context = null; observer = null; helper = null }

    override fun isScreencast() = true

    override fun onFrame(frame: VideoFrame) { observer?.onFrameCaptured(frame) }
}
