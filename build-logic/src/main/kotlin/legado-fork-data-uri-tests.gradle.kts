import org.jetbrains.kotlin.gradle.dsl.KotlinMultiplatformExtension

pluginManager.apply("legado-fork-c1-native-tests")

// Stage only the URI contract so unrelated desktop dependencies do not enter :data.
val stageUpstreamUriTests = tasks.register<Sync>("stageUpstreamUriTests") {
    from(rootProject.file("desktop/src/test/kotlin")) {
        include("io/legado/app/utils/UriCanonicalTest.kt")
    }
    into(layout.buildDirectory.dir("generated/upstreamUriTests"))
}

extensions.configure<KotlinMultiplatformExtension> {
    sourceSets.configureEach {
        if (name == "jvmTest") {
            kotlin.srcDir(stageUpstreamUriTests)
        }
    }
}
