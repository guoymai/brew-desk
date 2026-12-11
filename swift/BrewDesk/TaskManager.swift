import Foundation

final class BrewTask {
    let id = UUID().uuidString.replacingOccurrences(of: "-", with: "")
    let lock = NSLock()
    var status = "running"
    var output = ""
    var returnCode: Int32? = nil
    var done = false
    var created = Date()

    func append(_ text: String) {
        lock.lock()
        output += text
        if output.utf8.count > 200_000 {
            output = String(output.suffix(200_000))
        }
        lock.unlock()
    }

    func snapshot(since: Int) -> [String: Any] {
        lock.lock()
        defer { lock.unlock() }
        let chars = Array(output)
        let start = min(max(0, since), chars.count)
        return [
            "status": status,
            "output": String(chars[start...]),
            "returncode": returnCode as Any,
            "done": done,
            "next_index": chars.count,
        ]
    }

    func finish(code: Int32) {
        lock.lock()
        returnCode = code
        status = code == 0 ? "success" : "failed"
        done = true
        lock.unlock()
    }
}

final class TaskManager: @unchecked Sendable {
    static let shared = TaskManager()
    private let lock = NSLock()
    private var tasks: [String: BrewTask] = [:]

    func create() -> BrewTask {
        let task = BrewTask()
        lock.lock(); tasks[task.id] = task; lock.unlock()
        return task
    }

    func get(_ id: String) -> BrewTask? {
        lock.lock(); defer { lock.unlock() }
        return tasks[id]
    }

    func start(_ args: [String]) -> BrewTask {
        let task = create()
        BrewRunner.writeQueue.async {
            let result = BrewRunner.run(args, timeout: 600)
            let suffix = String(result.output.suffix(200_000))
            if !suffix.isEmpty { task.append(suffix) }
            task.finish(code: result.status)
        }
        return task
    }
}
