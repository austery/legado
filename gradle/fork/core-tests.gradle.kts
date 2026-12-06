import org.jetbrains.kotlin.gradle.dsl.KotlinMultiplatformExtension
import org.jetbrains.kotlin.gradle.plugin.mpp.KotlinNativeTarget
import org.jetbrains.kotlin.gradle.plugin.mpp.TestExecutable

val catalog = extensions.getByType<VersionCatalogsExtension>().named("libs")
val kotlinTest = catalog.findLibrary("jetbrains-kotlin-test").get()

extensions.configure<KotlinMultiplatformExtension> {
    targets.withType<KotlinNativeTarget>().matching { it.name == "iosSimulatorArm64" }.configureEach {
        binaries.withType<TestExecutable>().configureEach {
            val nativeLibDir = rootProject.file("data/build/iosNativeLibs/ios_simulator_arm64")
            linkerOpts("-L${nativeLibDir.absolutePath}", "-lquickjs", "-lsqlite3")
        }
    }
    sourceSets.named("commonTest") {
        dependencies { implementation(kotlinTest) }
    }
}
