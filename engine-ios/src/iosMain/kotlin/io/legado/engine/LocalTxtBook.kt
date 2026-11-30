package io.legado.engine

import io.legado.app.constant.BookType
import io.legado.app.data.AppDatabaseProviders
import io.legado.app.data.dao.NativeLocalBookPolicy
import io.legado.app.data.dao.NativeShelfEntry
import io.legado.app.data.dao.NativeShelfException
import io.legado.app.data.entities.Book
import io.legado.app.data.entities.BookChapter
import io.legado.app.help.file.AppFilesDirs
import io.legado.app.model.fileBook.TextFile
import io.legado.app.utils.File
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import okio.FileSystem
import okio.IOException
import okio.Path
import okio.Path.Companion.toPath

/** App-owned immutable TXT books and their existing storage and reading rules. */
internal object LocalTxtBook : NativeLocalBookPolicy {
    const val MAX_BYTES = 10L * 1024 * 1024
    private const val PREFIX = "native-txt://"
    private const val FILE_NAME = "book.txt"

    fun root(): String = File(AppFilesDirs.get().filesDir, "books/native-txt").absolutePath
    fun identity(digest: String): String {
        require(Regex("[0-9a-f]{64}").matches(digest))
        return "$PREFIX$digest/$FILE_NAME"
    }
    fun path(book: Book): String {
        require(owns(book)) { "Unrecognized local TXT identity" }
        return File(root(), book.bookUrl.removePrefix(PREFIX)).absolutePath
    }
    override fun owns(book: Book): Boolean = runCatching {
        if (book.type and BookType.local == 0 || book.type and BookType.text == 0 || book.origin != book.bookUrl) return false
        val prefix = PREFIX
        book.bookUrl.startsWith(prefix) &&
            Regex("[0-9a-f]{64}/book\\.txt").matches(book.bookUrl.removePrefix(prefix))
    }.getOrDefault(false)

    fun path(root: Path, digest: String): Path = root / digest / FILE_NAME

    fun sourceName(book: Book): String? = if (owns(book)) "Local TXT" else null

    fun requireSourceSwitchAllowed(book: Book) {
        require(!owns(book)) { "Local TXT books cannot switch network sources" }
    }

    fun requireNetworkUpdateAllowed(book: Book) {
        require(!owns(book)) { "Local TXT books do not have network updates" }
    }

    fun verifyIfOwned(book: Book) {
        if (owns(book)) verify(book)
    }

    /** A missing, unreadable or changed owned copy is unavailable local content, never a network failure. */
    fun verify(book: Book): Long {
        val path = path(book).toPath()
        return matchingSize(path, path.parent!!.name, null)
            ?: throw CacheUnavailable("The saved TXT file is missing or has changed")
    }

    suspend fun repairStoredCatalog(entry: NativeShelfEntry): NativeShelfEntry {
        val readableIds = readableVolumeIds(entry.book, entry.chapters)
        if (readableIds.isEmpty()) return entry
        currentCoroutineContext().ensureActive()
        return shelfStorage {
            AppDatabaseProviders.get().appDb.nativeShelfDao
                .correctLocalTxtVolumeFlags(entry.book.bookUrl, entry.chapters, readableIds)
        }
    }

    // TextFileCore.analyze can classify a whole chapter from its blank suffix after a TOC read boundary.
    // Check the complete stored range using the same content reader as the reading screen.
    suspend fun readableVolumeIds(book: Book, catalog: List<BookChapter>): Set<String> {
        val volumes = catalog.filter { it.isVolume }
        if (volumes.isEmpty()) return emptySet()
        val size = verify(book)
        TextFile.clear()
        try {
            val readable = mutableSetOf<String>()
            for (chapter in volumes) {
                currentCoroutineContext().ensureActive()
                val start = chapter.start
                val end = chapter.end
                if (start == null || end == null || start < 0 || end > size || start >= end) {
                    throw CacheUnavailable("The saved TXT catalog has an unreadable chapter range")
                }
                if (readBody(book, chapter).isNotBlank()) readable.add(chapter.url)
            }
            if (readable.isNotEmpty()) verify(book)
            return readable
        } finally {
            TextFile.clear()
        }
    }

    fun readChapter(book: Book, chapter: BookChapter): String {
        TextFile.clear()
        val body = readBody(book, chapter)
        if (body.isEmpty()) throw CacheUnavailable("TXT chapter is empty")
        return body
    }

    /** The owned copy can disappear after verification. Surface a failed read to the caller. */
    private fun readBody(book: Book, chapter: BookChapter): String = try {
        TextFile.getContent(book, chapter)
    } catch (_: IOException) {
        throw CacheUnavailable("The saved TXT file is missing or has changed")
    }

    fun matchingSize(path: Path, digest: String, expectedSize: Long?): Long? = try {
        val fs = FileSystem.SYSTEM
        val size = fs.metadata(path).size
        if (size != null && size in 1..MAX_BYTES && (expectedSize == null || size == expectedSize) &&
            fs.read(path) { readByteString().sha256().hex() } == digest) size else null
    } catch (_: IOException) { null }

    /** Shelf database and local parsing; typed failures and input checks keep their own classification. */
    inline fun <T> shelfStorage(action: () -> T): T = try { action() }
        catch (error: CancellationException) { throw error }
        catch (error: NativeShelfException) { throw error }
        catch (error: IllegalArgumentException) { throw error }
        catch (error: CacheUnavailable) { throw error }
        // An upstream TOC rule timing out on the file's content is a rule failure, not storage.
        catch (error: io.legado.app.exception.RegexTimeoutException) { throw error }
        catch (error: Exception) { throw ShelfStorageFailure(error.message ?: "Shelf storage failed", error) }
}
