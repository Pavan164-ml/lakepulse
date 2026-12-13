package dev.pulselake.sync

import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.button.MaterialButton
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import java.time.LocalDate
import java.time.format.DateTimeFormatter

/**
 * Today's habits as pill chips grouped like Habit Studio (core, daily, bonus): tap to tick, long-press to undo.
 * Below them a 20-second evening check-in: mood and energy 1-5 plus up to three tags. Works offline.
 */
class HabitsActivity : AppCompatActivity() {
    private lateinit var store: HabitStore
    private lateinit var p: Look.Palette
    private lateinit var summary: TextView
    private lateinit var bar: ProgressBar
    private var habits: List<Habit> = emptyList()

    private fun dp(v: Int) = Look.dp(this, v)

    private fun text(t: String, size: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
        text = t; textSize = size; setTextColor(color); if (bold) typeface = Typeface.DEFAULT_BOLD
    }

    private fun label(t: String) = text(t.uppercase(), 11f, p.muted).apply {
        letterSpacing = 0.08f; setPadding(0, dp(14), 0, dp(4))
    }

    private fun card() = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = Look.card(this@HabitsActivity, p)
        setPadding(dp(16), dp(16), dp(16), dp(16))
        layoutParams = LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(12) }
    }

    private fun paint(chip: Chip, on: Boolean, accent: Int) {
        chip.chipBackgroundColor = ColorStateList.valueOf(if (on) accent else p.card)
        chip.chipStrokeColor = ColorStateList.valueOf(if (on) accent else p.stroke)
        chip.setTextColor(if (on) Color.WHITE else p.text)
    }

    private fun chip(t: String) = Chip(this).apply {
        text = t; isCheckable = false; chipStrokeWidth = dp(1).toFloat(); textSize = 14f
    }

    /** A row of chips where one can be picked; returns the group. */
    private fun pickRow(labels: List<String>, accent: Int, onPick: (Int) -> Unit) = ChipGroup(this).apply {
        val chips = labels.map { chip(it) }
        chips.forEachIndexed { i, c ->
            paint(c, false, accent)
            c.setOnClickListener { chips.forEach { paint(it, false, accent) }; paint(c, true, accent); onPick(i + 1) }
            addView(c)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val settings = Settings(this)
        if (!settings.isComplete()) {  // first run: connect to Databricks before anything else
            startActivity(android.content.Intent(this, MainActivity::class.java)); finish(); return
        }
        store = HabitStore(settings)
        p = Look.palette(this)
        habits = store.habitsToday()
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(16), dp(16), dp(16))
        }

        val header = card()
        header.addView(text("Today", 26f, p.text, bold = true))
        header.addView(text(LocalDate.now().format(DateTimeFormatter.ofPattern("EEEE, d MMM")), 14f, p.muted))
        summary = text("", 15f, p.text).apply { setPadding(0, dp(10), 0, dp(6)) }
        header.addView(summary)
        bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100; progressTintList = ColorStateList.valueOf(Look.ACCENTS[0])
            progressBackgroundTintList = ColorStateList.valueOf(p.stroke)
        }
        header.addView(bar)
        col.addView(header)

        val body = card()
        body.addView(text("Tap to tick · long-press to undo", 13f, p.muted))
        if (habits.isEmpty()) {
            body.addView(text("No habit list yet. It downloads on the next sync (tap Sync now on the main screen).",
                14f, p.text))
        }
        val groups = listOf("core" to "Core · the week is judged on these", "daily" to "Daily habits", "bonus" to "Bonus")
        for ((g, title) in groups) {
            val inGroup = habits.filter { it.group == g }
            if (inGroup.isEmpty()) continue
            body.addView(label(title))
            val row = ChipGroup(this)
            inGroup.forEachIndexed { i, h ->
                val accent = when (g) { "core" -> Look.ACCENTS[i % 4]; "bonus" -> Look.ACCENTS[1]; else -> Look.ACCENTS[4] }
                val c = chip(h.name)
                paint(c, h.id in store.doneToday(), accent)
                c.setOnClickListener { store.set(h.id, true); paint(c, true, accent); refresh(); HabitStore.syncSoon(this) }
                c.setOnLongClickListener {
                    store.set(h.id, false); paint(c, false, accent); refresh(); HabitStore.syncSoon(this); true
                }
                row.addView(c)
            }
            body.addView(row)
        }
        col.addView(body)

        var mood = 0
        var energy = 0
        val tags = linkedSetOf<String>()
        val check = card()
        check.addView(text("Evening check-in", 18f, p.text, bold = true))
        check.addView(label("Mood"))
        check.addView(pickRow(listOf("😞 1", "😕 2", "😐 3", "🙂 4", "😄 5"), Look.ACCENTS[0]) { mood = it })
        check.addView(label("Energy"))
        check.addView(pickRow(listOf("🪫 1", "2", "3", "4", "⚡ 5"), Look.ACCENTS[3]) { energy = it })
        check.addView(label("Tags (optional, up to 3)"))
        val tagRow = ChipGroup(this)
        for (t in listOf("work_stress", "social", "travel", "sick", "late_screen")) {
            val c = chip(t.replace('_', ' '))
            paint(c, false, Look.ACCENTS[4])
            c.setOnClickListener {
                if (t in tags) { tags.remove(t); paint(c, false, Look.ACCENTS[4]) }
                else if (tags.size < 3) { tags.add(t); paint(c, true, Look.ACCENTS[4]) }
            }
            tagRow.addView(c)
        }
        check.addView(tagRow)
        check.addView(MaterialButton(this).apply {
            text = "Save check-in"
            backgroundTintList = ColorStateList.valueOf(Look.ACCENTS[0])
            setTextColor(Color.WHITE)
            layoutParams = LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(12) }
            setOnClickListener {
                if (mood == 0 || energy == 0) {
                    Toast.makeText(this@HabitsActivity, "Pick mood and energy first", Toast.LENGTH_SHORT).show()
                    return@setOnClickListener
                }
                store.checkin(mood, energy, tags.toList())
                HabitStore.syncSoon(this@HabitsActivity)
                Toast.makeText(this@HabitsActivity, "Saved. It uploads when you're online.", Toast.LENGTH_LONG).show()
            }
        })
        col.addView(check)
        col.addView(text("Settings and sync  ›", 14f, p.muted).apply {
            setPadding(dp(4), dp(8), dp(4), dp(24))
            setOnClickListener { startActivity(android.content.Intent(this@HabitsActivity, MainActivity::class.java)) }
        })

        setContentView(ScrollView(this).apply { setBackgroundColor(p.bg); addView(col) })
        refresh()
    }

    /** Core x/y and the day score, using the same rule as Habit Studio (scored habits only). */
    private fun refresh() {
        val done = store.doneToday()
        val core = habits.filter { it.group == "core" }
        val scored = habits.filter { it.scored && it.group != "bonus" }
        val pct = if (scored.isEmpty()) 0 else scored.count { it.id in done } * 100 / scored.size
        summary.text = "Core ${core.count { it.id in done }}/${core.size}  ·  Day score $pct%"
        bar.progress = pct
    }
}
