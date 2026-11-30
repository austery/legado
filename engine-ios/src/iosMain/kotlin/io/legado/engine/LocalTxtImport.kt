package io.legado.engine

import io.legado.app.constant.BookType
import io.legado.app.data.AppDatabaseProviders
import io.legado.app.data.dao.NativeShelfEntry
import io.legado.app.data.entities.Book
import io.legado.app.model.fileBook.TextFile
import io.legado.app.utils.File
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import okio.Buffer
import okio.ByteString.Companion.toByteString
import okio.FileSystem
import okio.HashingSink
import okio.IOException
import okio.Path.Companion.toPath
import okio.buffer
import okio.use
import platform.Foundation.NSUUID

/** Called under the engine operation gate. Never refreshes an admitted local book. */
internal object LocalTxtImport {
    suspend fun import(path: String, filename: String): NativeShelfEntry {
        require(filename.endsWith(".txt", ignoreCase = true)) { "Choose one UTF-8 TXT file" }
        require(filename.isNotBlank() && '/' !in filename && '\\' !in filename) { "Invalid file name" }
        val fs = FileSystem.SYSTEM
        val root = LocalTxtBook.root().toPath()
        local { fs.createDirectories(root) }
        val staging = root / ("." + NSUUID().UUIDString + ".staging")
        var created: okio.Path? = null
        var createdIdentity: String? = null
        try {
            var count = 0L
            val hashing = HashingSink.sha256(local { fs.sink(staging) })
            // Reads of the picked file are classified first; the rest, including the final
            // flush when the staging sink closes, is owned storage.
            local {
                hashing.buffer().use { output ->
                    selected { fs.source(path.toPath()) }.buffer().use { input ->
                        val buffer = Buffer()
                        while (true) {
                            currentCoroutineContext().ensureActive()
                            val read = selected { input.read(buffer, 8192) }
                            if (read == -1L) break
                            count += read
                            require(count <= LocalTxtBook.MAX_BYTES) { "TXT files must be at most 10 MiB" }
                            output.write(buffer, read)
                        }
                    }
                }
            }
            require(count > 0) { "The TXT file is empty" }
            val bytes = local { fs.read(staging) { readByteArray() } }
            val text = runCatching { bytes.decodeToString(throwOnInvalidSequence = true) }.getOrNull()
                ?.removePrefix("\uFEFF") ?: throw IllegalArgumentException("The TXT file must use UTF-8 encoding")
            require(text.isNotBlank() && '\u0000' !in text) { "The TXT file has no readable text" }
            val digest = hashing.hash.hex()
            if (bytes.toByteString().sha256().hex() != digest) throw ShelfStorageFailure("The staged TXT copy could not be verified")
            val target = LocalTxtBook.path(root, digest)
            local { fs.createDirectories(target.parent!!) }
            if (local { fs.exists(target) }) {
                // Never overwrite an owned copy that no longer matches its digest.
                if (LocalTxtBook.matchingSize(target, digest, count) == null) throw CacheUnavailable("The existing TXT copy has changed; import was not applied")
            } else {
                local { fs.atomicMove(staging, target) }
                created = target
                createdIdentity = LocalTxtBook.identity(digest)
            }
            val reference = LocalTxtBook.identity(digest)
            val existing = LocalTxtBook.shelfStorage { AppDatabaseProviders.get().appDb.bookDao.getBook(reference) }
            if (existing != null) {
                require(LocalTxtBook.owns(existing)) { "Local identity conflict" }
                return LocalTxtBook.shelfStorage { AppDatabaseProviders.get().appDb.nativeShelfDao.admitLocalTxt(existing, emptyList()) }
            }
            val candidate = Book(bookUrl = reference, origin = reference, originName = filename,
                name = filename.substringBeforeLast('.'), type = BookType.text or BookType.local,
                charset = "UTF-8", latestChapterTime = File(target.toString()).lastModified())
            TextFile.clear()
            // Upstream parsing reads the owned copy and the TOC rule table; its failures here are local storage.
            // Upstream keeps the parent of a split long chapter as an empty, non-volume entry.
            // The native reader opens every listed entry, so the catalog admits only the split parts.
            val catalog = LocalTxtBook.shelfStorage { TextFile.getChapterList(candidate) }.filter { it.start != it.end }
            catalog.forEachIndexed { index, chapter -> chapter.index = index }
            require(catalog.isNotEmpty()) { "The TXT file has no chapters" }
            // Upstream counts its three-byte BOM probe as body, so a shorter file would read past its end.
            catalog.last().let { last -> if ((last.end ?: 0L) > count) last.end = count }
            candidate.totalChapterNum = catalog.size
            candidate.latestChapterTitle = catalog.last().title
            val readableIds = LocalTxtBook.readableVolumeIds(candidate, catalog)
            val verifiedCatalog = catalog.map { if (it.url in readableIds) it.copy(isVolume = false) else it }
            currentCoroutineContext().ensureActive()
            return withContext(NonCancellable) {
                LocalTxtBook.shelfStorage { AppDatabaseProviders.get().appDb.nativeShelfDao.admitLocalTxt(candidate, verifiedCatalog) }
            }
        } finally {
            withContext(NonCancellable) {
                // A failed database lookup leaves admission uncertain. Preserve the copy.
                try {
                    created?.let { path ->
                        val absent = runCatching {
                            AppDatabaseProviders.get().appDb.bookDao.getBook(requireNotNull(createdIdentity)) == null
                        }.getOrDefault(false)
                        if (absent) runCatching {
                            fs.delete(path, mustExist = false)
                            val parent = requireNotNull(path.parent)
                            if (fs.list(parent).isEmpty()) fs.delete(parent)
                        }
                    }
                } finally {
                    try { runCatching { fs.delete(staging, mustExist = false) } }
                    finally { TextFile.clear() }
                }
            }
        }
    }

    /** Owned staging/copy I/O. */
    private inline fun <T> local(action: () -> T): T = try { action() }
        catch (error: IOException) { throw ShelfStorageFailure(error.message ?: "Local TXT storage failed", error) }

    /** The picked file: unreadable input is the user's choice to retry, not a network failure. */
    private inline fun <T> selected(action: () -> T): T = try { action() }
        catch (error: IOException) { throw IllegalArgumentException("The selected file cannot be read", error) }
}
