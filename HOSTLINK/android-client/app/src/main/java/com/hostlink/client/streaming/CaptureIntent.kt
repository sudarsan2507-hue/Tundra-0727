package com.hostlink.client.streaming

import android.content.Intent
import android.media.projection.MediaProjectionConfig
import android.media.projection.MediaProjectionManager
import android.os.Build

/**
 * Android's screen-capture consent intent. On Android 14+ it asks for the whole default display,
 * so the system dialog offers only "Entire screen" (no single-app sharing). The owner must still
 * approve it: Android does not allow skipping this dialog.
 */
fun MediaProjectionManager.wholeScreenCaptureIntent(): Intent =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
        createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay())
    else createScreenCaptureIntent()
