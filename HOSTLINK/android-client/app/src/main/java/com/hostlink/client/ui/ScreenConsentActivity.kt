package com.hostlink.client.ui

import com.hostlink.client.streaming.wholeScreenCaptureIntent
import android.app.Activity
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Bundle
import com.hostlink.client.services.HostLinkService

/** Asks Android for a (new) screen-capture consent; Android 14+ consents are single-use. */
class ScreenConsentActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (HostLinkService.current?.session == null) { finish(); return }
        val mpm = getSystemService(MediaProjectionManager::class.java)!!
        @Suppress("DEPRECATION") startActivityForResult(mpm.wholeScreenCaptureIntent(), 1)
    }

    @Deprecated("platform Activity API")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        HostLinkService.current?.onScreenConsent(if (resultCode == RESULT_OK) data else null)
        finish()
    }
}
