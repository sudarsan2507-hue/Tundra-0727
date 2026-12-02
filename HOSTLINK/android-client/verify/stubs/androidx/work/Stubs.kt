package androidx.work

// Minimal signatures of the androidx.work APIs used by ReconnectWorker (verification only;
// the real app depends on androidx.work:work-runtime-ktx, which lives on Google Maven).
import android.content.Context
import java.util.concurrent.TimeUnit

class WorkerParameters
abstract class ListenableWorker(val applicationContext: Context, params: WorkerParameters) {
    open class Result { companion object { fun success() = Result(); fun retry() = Result(); fun failure() = Result() } }
}
abstract class Worker(context: Context, params: WorkerParameters) : ListenableWorker(context, params) {
    abstract fun doWork(): Result
}
enum class NetworkType { CONNECTED }
enum class ExistingPeriodicWorkPolicy { KEEP }
class Constraints { class Builder { fun setRequiredNetworkType(t: NetworkType) = this; fun build() = Constraints() } }
class PeriodicWorkRequest
class PeriodicWorkRequestBuilder<T : ListenableWorker>(interval: Long, unit: TimeUnit) {
    fun setConstraints(c: Constraints) = this
    fun build() = PeriodicWorkRequest()
}
class WorkManager {
    fun enqueueUniquePeriodicWork(name: String, policy: ExistingPeriodicWorkPolicy, req: PeriodicWorkRequest): Any = Unit
    fun cancelUniqueWork(name: String): Any = Unit
    companion object { fun getInstance(c: Context) = WorkManager() }
}
