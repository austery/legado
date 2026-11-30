package io.legado.app.data.dao

import io.legado.app.data.entities.Book
import kotlin.concurrent.Volatile

// FORK-PATCH(local-txt): Native DAOs ask the host which local books it owns.
fun interface NativeLocalBookPolicy {
    fun owns(book: Book): Boolean
}

object NativeLocalBookPolicies {
    private val deny = NativeLocalBookPolicy { false }

    @Volatile
    private var policy = deny

    fun register(policy: NativeLocalBookPolicy) {
        this.policy = policy
    }

    fun get(): NativeLocalBookPolicy = policy

    /** Restore the unregistered behavior in tests. */
    fun reset() {
        policy = deny
    }
}
