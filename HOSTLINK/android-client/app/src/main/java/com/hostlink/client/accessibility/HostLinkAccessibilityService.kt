package com.hostlink.client.accessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Context
import android.content.Intent
import android.graphics.Path
import android.view.accessibility.AccessibilityWindowInfo
import android.os.Looper
import android.os.Handler
import android.graphics.Rect
import android.graphics.Point
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import com.hostlink.client.app.Log
import org.json.JSONObject

/**
 * Performs REMOTE_INPUT actions. It must be enabled by the owner in
 * Settings > Accessibility; Android shows its own warning when doing so. Inputs are only
 * executed while a session the owner accepted (with "remote_input" granted) is active —
 * that check happens in SessionManager before calling [perform].
 */
class HostLinkAccessibilityService : AccessibilityService() {

    override fun onServiceConnected() {
        instance = this
        Log.i(TAG, "accessibility service connected")
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit
    override fun onInterrupt() = Unit

    override fun onDestroy() {
        if (instance === this) instance = null
        super.onDestroy()
    }

    /** Real display size in pixels (the screen stream is a scaled copy, so normalised coords map 1:1). */
    private fun displaySize(): Point {
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val b = wm.maximumWindowMetrics.bounds
            Point(b.width(), b.height())
        } else {
            @Suppress("DEPRECATION")
            Point().also { wm.defaultDisplay.getRealSize(it) }
        }
    }

    /** Returns null on success or an error string. */
    fun perform(p: JSONObject): String? {
        val size = displaySize()
        fun px(key: String) = (p.optDouble(key, 0.0).coerceIn(0.0, 1.0) * (if (key.startsWith("x")) size.x - 1 else size.y - 1)).toFloat()
        return when (p.optString("action")) {
            "tap" -> gesture(line(px("x"), px("y"), px("x"), px("y")), 60)
            "long_press" -> gesture(line(px("x"), px("y"), px("x"), px("y")), 800)
            "swipe" -> gesture(line(px("x"), px("y"), px("x2"), px("y2")), p.optLong("duration_ms", 300).coerceIn(50, 5000))
            "scroll" -> {
                val x = px("x"); val y = px("y")
                val dy = size.y * 0.3f; val dx = size.x * 0.3f
                // Finger moves opposite to the content direction.
                val path = when (p.optString("direction")) {
                    "down" -> line(x, y, x, (y - dy).coerceAtLeast(0f))
                    "up" -> line(x, y, x, (y + dy).coerceAtMost(size.y - 1f))
                    "right" -> line(x, y, (x - dx).coerceAtLeast(0f), y)
                    else -> line(x, y, (x + dx).coerceAtMost(size.x - 1f), y)
                }
                gesture(path, 250)
            }
            "key" -> key(p.optString("key"))
            "text" -> typeText(p.optString("text"))
            else -> "unsupported action"
        }
    }

    private fun line(x1: Float, y1: Float, x2: Float, y2: Float) = Path().apply { moveTo(x1, y1); lineTo(x2, y2) }

    private fun gesture(path: Path, durationMs: Long): String? {
        // Gestures (tap, swipe, scroll) need Android 7.0+; Back/Home/text still work on Android 6.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return "tap/swipe needs Android 7.0+"
        val g = GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, durationMs)).build()
        return if (dispatchGesture(g, null, null)) null else "gesture rejected by Android"
    }

    private fun key(k: String): String? {
        val action = when (k) {
            "back" -> GLOBAL_ACTION_BACK
            "home" -> GLOBAL_ACTION_HOME
            "recents" -> GLOBAL_ACTION_RECENTS
            "notifications" -> return openShade(quick = false)
            "quick_settings" -> return openShade(quick = true)
            "enter" -> return imeEnter()
            "backspace" -> return backspace()
            else -> return "unsupported key $k"
        }
        return if (performGlobalAction(action)) null else "global action not available"
    }

    private val main = Handler(Looper.getMainLooper())

    /**
     * Opens the notification shade / quick settings. Some phones (e.g. OxygenOS / ColorOS) ignore the
     * global action, so if the shade is not open shortly after, pull it down with a swipe from the top edge.
     */
    private fun openShade(quick: Boolean): String? {
        val ok = performGlobalAction(if (quick) GLOBAL_ACTION_QUICK_SETTINGS else GLOBAL_ACTION_NOTIFICATIONS)
        main.postDelayed({
            if (shadeOpen()) return@postDelayed
            Log.i(TAG, "shade did not open via global action (ok=$ok); swiping from the top edge")
            val size = displaySize()
            val x = size.x / 2f
            gesture(line(x, 2f, x, size.y * 0.55f), 250)
            if (quick) main.postDelayed({ gesture(line(x, size.y * 0.25f, x, size.y * 0.85f), 250) }, 600)
        }, if (ok) 500L else 0L)
        return null
    }

    /** True if a large System UI window (the pulled-down shade) is showing. */
    private fun shadeOpen(): Boolean = try {
        val half = displaySize().y / 2
        windows.any { w ->
            val r = Rect().also { w.getBoundsInScreen(it) }
            w.type == AccessibilityWindowInfo.TYPE_SYSTEM && r.height() > half && w.root?.packageName == "com.android.systemui"
        }
    } catch (e: Exception) { false }

    private fun focusedInput(): AccessibilityNodeInfo? =
        rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)?.takeIf { it.isEditable }

    /**
     * Text entry uses ACTION_SET_TEXT on the focused editable field. Apps that draw their own
     * text widgets, and password fields in some apps, may not support it.
     */
    private fun typeText(text: String): String? {
        val node = focusedInput() ?: return "no editable field is focused on the phone (tap one first)"
        val current = if (node.isShowingHintTextCompat()) "" else node.text?.toString().orEmpty()
        val start = node.textSelectionStart.takeIf { it in 0..current.length } ?: current.length
        val end = node.textSelectionEnd.takeIf { it in start..current.length } ?: start
        val updated = current.substring(0, start) + text + current.substring(end)
        return setText(node, updated, start + text.length)
    }

    private fun backspace(): String? {
        val node = focusedInput() ?: return "no editable field is focused"
        val current = if (node.isShowingHintTextCompat()) "" else node.text?.toString().orEmpty()
        val start = node.textSelectionStart.takeIf { it in 0..current.length } ?: current.length
        val end = node.textSelectionEnd.takeIf { it in start..current.length } ?: start
        if (current.isEmpty() || (start == 0 && end == 0)) return null
        val updated = if (end > start) current.removeRange(start, end) else current.removeRange(start - 1, start)
        return setText(node, updated, if (end > start) start else start - 1)
    }

    private fun setText(node: AccessibilityNodeInfo, value: String, cursor: Int): String? {
        val args = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, value) }
        if (!node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) return "field does not accept text input"
        val sel = Bundle().apply {
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, cursor)
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, cursor)
        }
        node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, sel)
        return null
    }

    private fun imeEnter(): String? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return "Enter key needs Android 11+"
        val node = focusedInput() ?: return "no editable field is focused"
        return if (node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)) null else "field has no IME action"
    }

    private fun AccessibilityNodeInfo.isShowingHintTextCompat(): Boolean =
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && isShowingHintText

    /** Starting activities from the background is allowed for apps with a bound accessibility service. */
    fun launch(intent: Intent): Boolean = try {
        startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    } catch (e: Exception) {
        Log.w(TAG, "launch via accessibility failed", e)
        false
    }

    companion object {
        private const val TAG = "a11y"
        @Volatile var instance: HostLinkAccessibilityService? = null
            private set

        fun isEnabled(context: Context): Boolean {
            val enabled = Settings.Secure.getString(context.contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES) ?: return false
            val me = "${context.packageName}/${HostLinkAccessibilityService::class.java.name}"
            return enabled.split(':').any { it.equals(me, ignoreCase = true) }
        }
    }
}
