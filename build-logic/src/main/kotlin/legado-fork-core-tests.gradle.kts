import org.jetbrains.kotlin.gradle.dsl.KotlinMultiplatformExtension
import org.jetbrains.kotlin.gradle.plugin.mpp.KotlinNativeTarget
import org.jetbrains.kotlin.gradle.plugin.mpp.TestExecutable

pluginManager.apply("legado-fork-c1-native-tests")

val catalog = extensions.getByType<VersionCatalogsExtension>().named("libs")
val kotlinTest = catalog.findLibrary("jetbrains-kotlin-test").get()

extensions.configure<KotlinMultiplatformExtension> {
    targets.withType<KotlinNativeTarget>().configureEach {
        if (name == "iosSimulatorArm64") {
            binaries.withType<TestExecutable>().configureEach {
                val nativeLibDir = rootProject.file("data/build/iosNativeLibs/ios_simulator_arm64")
                linkerOpts("-L${nativeLibDir.absolutePath}", "-lquickjs", "-lsqlite3")
            }
        }
    }
    sourceSets.configureEach {
        if (name == "commonTest") {
            dependencies { implementation(kotlinTest) }
        }
    }
}
