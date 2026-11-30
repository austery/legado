package io.legado.app.data

import androidx.room3.Room
import androidx.sqlite.driver.bundled.BundledSQLiteDriver
import io.legado.app.constant.BookType
import io.legado.app.data.dao.NativeChapterProjection
import io.legado.app.data.dao.NativeLocalBookPolicies
import io.legado.app.data.dao.NativeResumeException
import io.legado.app.data.dao.NativeResumeFailure
import io.legado.app.data.dao.NativeShelfException
import io.legado.app.data.dao.NativeShelfFailure
import io.legado.app.data.entities.Book
import io.legado.app.data.entities.BookChapter
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import org.junit.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

class NativeLocalBookPolicyIntegrationTest {
    @Test
    fun unregisteredPolicyRejectsLocalTxtInShelfResumeAndBookmarks() = runBlocking {
        val directory = Files.createTempDirectory("native-local-book-policy-").toFile()
        val db = Room.databaseBuilder<AppDatabase>(directory.resolve("test.db").absolutePath)
            .setDriver(BundledSQLiteDriver()).addMigrations(*DatabaseMigrations.migrations).build()
        val previousPolicy = NativeLocalBookPolicies.get()
        try {
            NativeLocalBookPolicies.reset()
            val identity = "native-txt://" + "a".repeat(64) + "/book.txt"
            val book = Book(bookUrl = identity, origin = identity, name = "Existing TXT",
                type = BookType.local or BookType.text)
            val chapter = BookChapter(bookUrl = identity, url = "stored-chapter", index = 0, title = "Chapter 1")
            val shelf = db.nativeShelfDao

            assertEquals("Only an app-owned TXT copy can be admitted", assertFailsWith<IllegalArgumentException> {
                shelf.admitLocalTxt(book, listOf(chapter))
            }.message)
            assertNull(db.bookDao.getBook(identity))

            db.bookDao.insert(book)
            db.bookChapterDao.insert(chapter)
            assertTrue(shelf.listBooks().isEmpty())
            assertEquals(NativeShelfFailure.UNSUPPORTED_BOOK, assertFailsWith<NativeShelfException> {
                shelf.openBook(identity, identity)
            }.failure)

            val projection = NativeChapterProjection.from(book)
            assertEquals(NativeResumeFailure.NOT_ON_SHELF, assertFailsWith<NativeResumeException> {
                db.nativeResumeDao.save(identity, identity, chapter.url, chapter.index, "Body", 0, 0, projection)
            }.failure)
            assertNull(db.nativeResumeDao.get(identity))
            assertEquals(NativeShelfFailure.NOT_ON_SHELF, assertFailsWith<NativeShelfException> {
                db.nativeBookmarkDao.save("mark", identity, identity, chapter.url, chapter.index, "Body", 0, projection)
            }.failure)
            assertEquals(NativeShelfFailure.NOT_ON_SHELF, assertFailsWith<NativeShelfException> {
                db.nativeBookmarkDao.list(identity, identity)
            }.failure)
            assertEquals(book, db.bookDao.getBook(identity))
            assertEquals(listOf(chapter), db.bookChapterDao.getChapterList(identity))
        } finally {
            NativeLocalBookPolicies.register(previousPolicy)
            db.close()
            directory.deleteRecursively()
        }
    }
}
