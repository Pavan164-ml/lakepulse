package dev.pulselake.sync

import android.content.Context
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.drawable.GradientDrawable

/** Colours and shapes. Dark follows the phone's setting and matches the Obsidian vault's dark look. */
object Look {
    data class Palette(val bg: Int, val card: Int, val stroke: Int, val text: Int, val muted: Int)

    // blue, orange, green, gold (the core streak colours in Habit Studio), purple for daily habits
    val ACCENTS = intArrayOf(0xFF4F7BF7.toInt(), 0xFFE0782F.toInt(), 0xFF3FAE7A.toInt(), 0xFFD4A22B.toInt(),
        0xFF9B6BE0.toInt())

    fun palette(ctx: Context): Palette {
        val night = (ctx.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) ==
            Configuration.UI_MODE_NIGHT_YES
        return if (night) Palette(0xFF1E1E1E.toInt(), 0xFF262626.toInt(), 0xFF3A3A3A.toInt(), 0xFFDADADA.toInt(),
            0xFF9A9A9A.toInt())
        else Palette(0xFFF7F7F7.toInt(), Color.WHITE, 0xFFE2E2E2.toInt(), 0xFF222222.toInt(), 0xFF6B6B6B.toInt())
    }

    fun dp(ctx: Context, v: Int) = (v * ctx.resources.displayMetrics.density).toInt()

    fun card(ctx: Context, p: Palette) = GradientDrawable().apply {
        setColor(p.card); cornerRadius = dp(ctx, 14).toFloat(); setStroke(dp(ctx, 1), p.stroke)
    }
}
