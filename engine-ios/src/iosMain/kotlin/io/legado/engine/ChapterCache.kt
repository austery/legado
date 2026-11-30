package io.legado.engine

import io.legado.app.data.entities.Book
import io.legado.app.data.entities.BookChapter
import io.legado.app.help.book.BookStorage
import okio.IOException

/** Keeps an unreadable body distinct from a missing body for offline status. */
internal fun BookStorage.readChapterCache(book: Book, chapter: BookChapter): Result<String?> = try {
    Result.success(getContent(book, chapter))
} catch (error: IOException) {
    Result.failure(error)
}
