import Foundation

private final class DataBox: @unchecked Sendable {
    let lock = NSLock()
    var data = Data()
    func append(_ chunk: Data) { lock.lock(); data.append(chunk); lock.unlock() }
    func value() -> Data { lock.lock(); defer { lock.unlock() }; return data }
}

enum BrewRunner {
    static let executable = "/opt/homebrew/bin/brew"
    static let writeQueue = DispatchQueue(label: "local.brewdesk.write", qos: .userInitiated)

    static func env() -> [String: String] {
        var e = ProcessInfo.processInfo.environment
        e["HOMEBREW_NO_AUTO_UPDATE"] = "1"
        e["HOMEBREW_NO_ENV_HINTS"] = "1"
        return e
    }

    static func decode(_ data: Data) -> String {
        String(data: data, encoding: .utf8) ?? String(decoding: data, as: UTF8.self)
    }

    static func run(_ args: [String], timeout: TimeInterval? = nil) -> (status: Int32, output: String) {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = args
        process.environment = env()
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        let box = DataBox()
        pipe.fileHandleForReading.readabilityHandler = { handle in
            let chunk = handle.availableData
            if !chunk.isEmpty { box.append(chunk) }
        }
        do {
            try process.run()
        } catch {
            return (-1, "error: \(error.localizedDescription)\n")
        }
        var timedOut = false
        if let timeout {
            let deadline = Date().addingTimeInterval(timeout)
            while process.isRunning && Date() < deadline {
                Thread.sleep(forTimeInterval: 0.05)
            }
            if process.isRunning {
                timedOut = true
                process.terminate()
            }
        }
        process.waitUntilExit()
        pipe.fileHandleForReading.readabilityHandler = nil
        let result = decode(box.value())
        if timedOut { return (-1, result + "\nerror: timeout\n") }
        return (process.terminationStatus, result)
    }

    static func runJSON(_ args: [String], timeout: TimeInterval? = nil) -> [String: Any]? {
        let result = run(args, timeout: timeout)
        guard result.status == 0, let data = result.output.data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data), let dict = obj as? [String: Any] else { return nil }
        return dict
    }
}
