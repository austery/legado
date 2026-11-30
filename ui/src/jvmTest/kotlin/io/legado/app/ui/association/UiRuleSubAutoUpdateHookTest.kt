package io.legado.app.ui.association

import androidx.room3.Room
import androidx.sqlite.driver.bundled.BundledSQLiteDriver
import io.legado.app.data.AppDatabase
import io.legado.app.data.AppDbAccessor
import io.legado.app.data.AppDbProviders
import io.legado.app.data.DatabaseMigrations
import io.legado.app.data.dao.HttpTTSDao
import io.legado.app.data.entities.HttpTTS
import io.legado.app.exception.NoStackTraceException
import io.legado.app.ui.book.info.edit.BookInfoEditIdentityIntegrationTest
import kotlinx.coroutines.runBlocking
import org.junit.Test
import java.nio.file.Files
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class UiRuleSubAutoUpdateHookTest {
    @Test fun databaseFailureIsNotAReportedImportAndCanBeRetried() = runBlocking {
        val directory = Files.createTempDirectory("legado-import-failure-").toFile()
        val database = Room.databaseBuilder<AppDatabase>(directory.resolve("test.db").absolutePath)
            .setDriver(BundledSQLiteDriver()).addMigrations(*DatabaseMigrations.migrations).build()
        val previous = runCatching { AppDbProviders.get() }.getOrNull()
        val real = BookInfoEditIdentityIntegrationTest.TestDatabaseAccessor(database)
        var fail = true
        val dao = object : HttpTTSDao by database.httpTTSDao {
            override suspend fun insert(vararg httpTTS: HttpTTS) {
                if (fail) throw IllegalStateException("Injected write failure")
                database.httpTTSDao.insert(*httpTTS)
            }
        }
        AppDbProviders.register(object : AppDbAccessor by real {
            override val httpTTSDao = dao
        })
        try {
            val hook = UiRuleSubAutoUpdateHook()
            val json = """[{"id":123,"name":"Fixture","url":"https://fixture.invalid/tts"}]"""
            // Upstream reports an uncommitted write as NoStackTraceException carrying the cause message.
            val error = assertFailsWith<NoStackTraceException> { hook.importByType(5, json) }
            assertEquals("Injected write failure", error.message)
            assertEquals(0, database.httpTTSDao.count())
            fail = false
            assertEquals(1, hook.importByType(5, json))
            assertEquals(1, database.httpTTSDao.count())
        } finally {
            if (previous != null) AppDbProviders.register(previous)
            database.close()
            directory.deleteRecursively()
        }
    }
}
