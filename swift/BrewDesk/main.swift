import Foundation
import AppKit
import Darwin

let supportDir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!.appendingPathComponent("BrewDesk")
try? FileManager.default.createDirectory(at: supportDir, withIntermediateDirectories: true)
let lockPath = supportDir.appendingPathComponent("instance.lock").path
let urlPath = supportDir.appendingPathComponent("server-url.txt")
let lockFD = Darwin.open(lockPath, O_CREAT | O_RDWR, 0o600)

if lockFD >= 0 && flock(lockFD, LOCK_EX | LOCK_NB) != 0 {
    if let text = try? String(contentsOf: urlPath, encoding: .utf8),
       let existing = URL(string: text.trimmingCharacters(in: .whitespacesAndNewlines)) {
        NSWorkspace.shared.open(existing)
    }
    Darwin.exit(0)
}

let server = BrewServer()
do {
    let url = try server.start()
    try url.absoluteString.write(to: urlPath, atomically: true, encoding: .utf8)
    FileHandle.standardOutput.write("Brew Desk running at \(url.absoluteString)\n".data(using: .utf8)!)
    if ProcessInfo.processInfo.environment["BREWDESK_NO_OPEN"] != "1" { NSWorkspace.shared.open(url) }
    NSApplication.shared.setActivationPolicy(.regular)
    NSApplication.shared.run()
} catch {
    FileHandle.standardError.write("Brew Desk failed to start: \(error)\n".data(using: .utf8)!)
}
