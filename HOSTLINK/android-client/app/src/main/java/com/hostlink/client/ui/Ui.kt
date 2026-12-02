package com.hostlink.client.ui

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/** Small helpers for building the (deliberately simple, dependency-free) UI in code. */
object Ui {
    const val ACCENT = 0xFF1F7AE0.toInt()
    const val DANGER = 0xFFC62828.toInt()
    const val OK = 0xFF2E7D32.toInt()
    const val WARN = 0xFFEF6C00.toInt()
    const val MUTED = 0xFF6B7280.toInt()

    fun dp(c: Context, v: Int) = (v * c.resources.displayMetrics.density).toInt()

    fun column(c: Context, padding: Int = 16) = LinearLayout(c).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(dp(c, padding), dp(c, padding), dp(c, padding), dp(c, padding))
    }

    fun card(c: Context) = column(c, 14).apply {
        background = GradientDrawable().apply { setColor(Color.WHITE); cornerRadius = dp(c, 12).toFloat(); setStroke(dp(c, 1), 0xFFE2E8F0.toInt()) }
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { bottomMargin = dp(c, 12) }
    }

    fun title(c: Context, t: String, size: Float = 18f) = TextView(c).apply {
        text = t; textSize = size; setTypeface(typeface, Typeface.BOLD); setTextColor(0xFF111827.toInt())
        setPadding(0, 0, 0, dp(c, 6))
    }

    fun text(c: Context, t: String, color: Int = 0xFF374151.toInt(), size: Float = 14f) = TextView(c).apply {
        text = t; setTextColor(color); textSize = size; setPadding(0, dp(c, 2), 0, dp(c, 2))
    }

    fun button(c: Context, label: String, color: Int = ACCENT, onClick: () -> Unit) = Button(c).apply {
        text = label
        setTextColor(Color.WHITE)
        isAllCaps = false
        background = GradientDrawable().apply { setColor(color); cornerRadius = dp(c, 8).toFloat() }
        minHeight = dp(c, 48)
        contentDescription = label
        setOnClickListener { onClick() }
        layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
            .apply { topMargin = dp(c, 8) }
    }

    fun row(c: Context, vararg views: View) = LinearLayout(c).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        views.forEach { addView(it) }
    }
}
