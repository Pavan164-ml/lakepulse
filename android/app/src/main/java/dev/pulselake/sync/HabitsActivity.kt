package dev.pulselake.sync

import android.os.Bundle
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity

/**
 * Today's habits (tap to tick, long-press to undo) and a 20-second evening check-in: mood and energy 1-5
 * plus up to three optional tags from a fixed list. Works offline; ticks upload on the next sync.
 */
class HabitsActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val settings = Settings(this)
        val store = HabitStore(settings)
        val pad = (16 * resources.displayMetrics.density).toInt()
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(pad, pad, pad, pad) }
        fun title(t: String) = TextView(this).apply { text = t; textSize = 18f; setPadding(0, pad, 0, pad / 2) }

        col.addView(title("Today's habits"))
        col.addView(TextView(this).apply { text = "Tap to tick. Long-press to undo." })
        val habits = store.habitsToday()
        if (habits.isEmpty()) {
            col.addView(TextView(this).apply {
                text = "No habit list yet. It downloads on the next sync (tap Sync now on the main screen)."
            })
        }
        for (h in habits) {
            val b = Button(this)
            fun paint() { b.text = (if (h.id in store.doneToday()) "✓  " else "○  ") + h.name }
            paint()
            b.setOnClickListener { store.set(h.id, true); paint(); HabitStore.syncSoon(this) }
            b.setOnLongClickListener { store.set(h.id, false); paint(); HabitStore.syncSoon(this); true }
            col.addView(b)
        }

        col.addView(title("Evening check-in"))
        var mood = 0
        var energy = 0
        val tags = linkedSetOf<String>()

        fun scale(label: String, onPick: (Int) -> Unit): LinearLayout {
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            val buttons = (1..5).map { n ->
                Button(this).apply { text = "$n"; alpha = 0.5f; layoutParams = LinearLayout.LayoutParams(0, -2, 1f) }
            }
            buttons.forEachIndexed { i, b ->
                b.setOnClickListener { onPick(i + 1); buttons.forEach { it.alpha = 0.5f }; b.alpha = 1f }
                row.addView(b)
            }
            col.addView(TextView(this).apply { text = label })
            return row
        }
        col.addView(scale("Mood (1 low, 5 great)") { mood = it })
        col.addView(scale("Energy (1 drained, 5 energised)") { energy = it })

        col.addView(TextView(this).apply { text = "Tags (optional, up to 3)" })
        val tagRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        for (t in listOf("work_stress", "social", "travel", "sick", "late_screen")) {
            tagRow.addView(Button(this).apply {
                text = t.replace('_', ' '); alpha = 0.5f; textSize = 11f
                layoutParams = LinearLayout.LayoutParams(0, -2, 1f)
                setOnClickListener {
                    if (t in tags) { tags.remove(t); alpha = 0.5f } else if (tags.size < 3) { tags.add(t); alpha = 1f }
                }
            })
        }
        col.addView(tagRow)
        col.addView(Button(this).apply {
            text = "Save check-in"
            setOnClickListener {
                if (mood == 0 || energy == 0) {
                    Toast.makeText(this@HabitsActivity, "Pick mood and energy first", Toast.LENGTH_SHORT).show()
                    return@setOnClickListener
                }
                store.checkin(mood, energy, tags.toList())
                HabitStore.syncSoon(this@HabitsActivity)
                Toast.makeText(this@HabitsActivity, "Saved. It uploads when you're online.", Toast.LENGTH_LONG).show()
                finish()
            }
        })
        col.visibility = View.VISIBLE
        setContentView(ScrollView(this).apply { addView(col) })
    }
}
