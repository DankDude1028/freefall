package com.foldharness.app.data

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase

@Database(
    entities = [TransactionEntity::class],
    version = 1,
    exportSchema = false
)
abstract class HarnessDatabase : RoomDatabase() {
    abstract fun transactionDao(): TransactionDao

    companion object {
        fun build(context: Context): HarnessDatabase =
            Room.databaseBuilder(
                context.applicationContext,
                HarnessDatabase::class.java,
                "foldharness_ledger.db"
            ).build()
    }
}
