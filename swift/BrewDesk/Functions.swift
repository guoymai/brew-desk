import Foundation

func dictArray(_ value: Any?) -> [[String: Any]] {
    guard let array = value as? [[String: Any]] else { return [] }
    return array
}

func stringArray(_ value: Any?) -> [String] {
    if let strings = value as? [String] { return strings }
    guard let array = value as? [Any] else { return [] }
    return array.compactMap { $0 as? String }
}

func stringValue(_ dict: [String: Any], _ key: String) -> String? {
    dict[key] as? String
}

func boolValue(_ dict: [String: Any], _ key: String) -> Bool {
    dict[key] as? Bool ?? false
}

func approxSizeMB(kind: String, name: String, version: String) -> NSNumber? {
    guard !name.isEmpty, !version.isEmpty else { return nil }
    let base = kind == "formula" ? "/opt/homebrew/Cellar" : "/opt/homebrew/Caskroom"
    let path = (((base as NSString).appendingPathComponent(name)) as NSString).appendingPathComponent(version)
    guard let enumerator = FileManager.default.enumerator(atPath: path) else { return nil }
    var total: Int64 = 0
    var count = 0
    while let item = enumerator.nextObject() as? String {
        count += 1
        if count > 50000 { break }
        let full = (path as NSString).appendingPathComponent(item)
        if let attrs = try? FileManager.default.attributesOfItem(atPath: full),
           let allocated = attrs[.size] as? NSNumber {
            total += allocated.int64Value
        }
    }
    return NSNumber(value: (Double(total) / 1048576.0).rounded(toPlaces: 1))
}

extension Double {
    func rounded(toPlaces places: Int) -> Double {
        let divisor = pow(10.0, Double(places))
        return (self * divisor).rounded() / divisor
    }
}

func buildPackages() -> [String: Any] {
    guard let installed = BrewRunner.runJSON(["list", "--json", "--versions"]),
          let outdated = BrewRunner.runJSON(["outdated", "--json=v2"]) else {
        return ["packages": [], "generated_at": "", "brew_version": "unknown", "error": "brew data unavailable"]
    }

    var outdatedMap: [String: [String: Any]] = [:]
    for (kind, key) in [("formula", "formulae"), ("cask", "casks")] {
        for entry in dictArray(outdated[key]) {
            if let name = stringValue(entry, "name") { outdatedMap["\(kind):\(name)"] = entry }
        }
    }

    var packages: [[String: Any]] = []
    for (kind, key) in [("formula", "formulae"), ("cask", "casks")] {
        for entry in dictArray(installed[key]) {
            guard let name = stringValue(entry, "name") ?? stringValue(entry, "token") else { continue }
            let versions = stringArray(entry["versions"])
            let version = stringValue(entry, "linked_version") ?? stringValue(entry, "optlinked_version") ?? versions.max() ?? ""
            let out = outdatedMap["\(kind):\(name)"]
            let pinned = out.map { boolValue($0, "pinned") } ?? (entry["pinned_version"] != nil)
            let latest = out.flatMap { stringValue($0, "current_version") }
            packages.append([
                "name": name,
                "kind": kind,
                "installed": version,
                "latest": latest as Any,
                "outdated": out != nil && !pinned,
                "pinned": pinned,
                "desc": "",
                "homepage": "",
                "size_mb": approxSizeMB(kind: kind, name: name, version: version) as Any,
                "leaf": false,
            ])
        }
    }

    let leavesResult = BrewRunner.run(["leaves", "--installed-on-request"], timeout: 60)
    if leavesResult.status == 0 {
        let names = Set(leavesResult.output.split(separator: "\n").map(String.init).filter { !$0.isEmpty })
        for i in packages.indices {
            if packages[i]["kind"] as? String == "formula", let name = packages[i]["name"] as? String, names.contains(name) {
                packages[i]["leaf"] = true
            }
        }
    }

    let formulaNames = packages.compactMap { $0["kind"] as? String == "formula" ? $0["name"] as? String : nil }
    for batch in stride(from: 0, to: min(formulaNames.count, 200), by: 20) {
        let slice = Array(formulaNames[batch..<min(batch + 20, formulaNames.count)])
        guard let info = BrewRunner.runJSON(["info", "--json=v2"] + slice, timeout: 90) else { continue }
        var meta: [String: [String: Any]] = [:]
        for entry in dictArray(info["formulae"]) {
            if let name = stringValue(entry, "name") { meta[name] = entry }
        }
        for i in packages.indices {
            guard packages[i]["kind"] as? String == "formula", let name = packages[i]["name"] as? String, let entry = meta[name] else { continue }
            if let desc = stringValue(entry, "desc") { packages[i]["desc"] = desc }
            if let homepage = stringValue(entry, "homepage") { packages[i]["homepage"] = homepage }
            if packages[i]["latest"] == nil || !(packages[i]["latest"] is String) {
                if let versions = entry["versions"] as? [String: Any], let stable = versions["stable"] as? String, stable != "HEAD" {
                    packages[i]["latest"] = stable
                }
            }
        }
    }

    packages.sort {
        let a = $0["outdated"] as? Bool ?? false
        let b = $1["outdated"] as? Bool ?? false
        if a != b { return a && !b }
        let ak = $0["kind"] as? String ?? ""
        let bk = $1["kind"] as? String ?? ""
        if ak != bk { return ak < bk }
        return ($0["name"] as? String ?? "") < ($1["name"] as? String ?? "")
    }

    let formatter = ISO8601DateFormatter()
    return [
        "packages": packages,
        "generated_at": formatter.string(from: Date()),
        "brew_version": (BrewRunner.run(["--version"], timeout: 20).output).trimmingCharacters(in: .whitespacesAndNewlines),
        "error": NSNull(),
    ]
}

func searchPackages(_ query: String) -> [String: Any] {
    guard !query.isEmpty, query.count <= 100,
          NSPredicate(format: "SELF MATCHES %@", #"^[A-Za-z0-9._@+ -]+$"#).evaluate(with: query) else {
        return ["results": [], "error": "invalid query"]
    }
    let installed = BrewRunner.runJSON(["list", "--json", "--versions"]) ?? [:]
    var installedNames: Set<String> = []
    for (kind, key) in [("formula", "formulae"), ("cask", "casks")] {
        for entry in dictArray(installed[key]) {
            if let name = stringValue(entry, "name") ?? stringValue(entry, "token") { installedNames.insert("\(kind):\(name)") }
        }
    }
    var results: [[String: Any]] = []
    var seen: Set<String> = []
    for (kind, args) in [("formula", ["search", "--formula", query]), ("cask", ["search", "--cask", query])] {
        let result = BrewRunner.run(args, timeout: 60)
        if result.status != 0 { return ["results": [], "error": result.output.trimmingCharacters(in: .whitespacesAndNewlines)] }
        for line in result.output.split(separator: "\n") {
            let name = String(line).trimmingCharacters(in: .whitespacesAndNewlines)
            if name.isEmpty || name.contains("/") { continue }
            let key = "\(kind):\(name)"
            if seen.contains(key) { continue }
            seen.insert(key)
            results.append(["name": name, "kind": kind, "installed": installedNames.contains(key)])
        }
    }
    return ["results": results, "error": NSNull()]
}

func packageDetail(name: String, kind: String) -> [String: Any] {
    let flag = kind == "formula" ? "--formula" : "--cask"
    let deps = BrewRunner.run(["deps", "--installed", "--direct", flag, "--", name], timeout: 60)
    let uses = BrewRunner.run(["uses", "--installed", flag, "--", name], timeout: 60)
    let log = BrewRunner.run(["log", "--oneline", "-n", "8", flag, "--", name], timeout: 60)
    return [
        "deps": deps.output.split(separator: "\n").map(String.init).filter { !$0.isEmpty },
        "dependents": uses.output.split(separator: "\n").map(String.init).filter { !$0.isEmpty },
        "log": log.output.trimmingCharacters(in: .whitespacesAndNewlines),
        "error": NSNull(),
    ]
}

func autoremovePreview() -> [String: Any] {
    let result = BrewRunner.run(["autoremove", "--dry-run"], timeout: 120)
    let lines = result.output.split(separator: "\n").map(String.init).filter { !$0.isEmpty }
    return ["lines": Array(lines.prefix(100)), "item_count": lines.count, "error": result.status == 0 ? NSNull() : result.output]
}

func cleanupPreview() -> [String: Any] {
    let result = BrewRunner.run(["cleanup", "-n"], timeout: 120)
    let lines = result.output.split(separator: "\n").map(String.init).filter { $0.hasPrefix("Would remove:") }
    var total = 0.0
    let pattern = try? NSRegularExpression(pattern: #"([\d.]+)\s*(B|KB|MB|GB)"#, options: .caseInsensitive)
    for line in lines {
        guard let regex = pattern else { break }
        let ns = line as NSString
        if let match = regex.firstMatch(in: line, range: NSRange(location: 0, length: ns.length)), match.numberOfRanges >= 3 {
            let value = Double(ns.substring(with: match.range(at: 1))) ?? 0
            let unit = ns.substring(with: match.range(at: 2)).uppercased()
            let factor: Double = unit == "GB" ? 1024 : unit == "MB" ? 1 : unit == "KB" ? 1/1024 : 1/1048576
            total += value * factor
        }
    }
    return ["lines": Array(lines.prefix(50)), "item_count": lines.count, "estimated_mb": NSNumber(value: total.rounded(toPlaces: 1)), "error": result.status == 0 ? NSNull() : result.output]
}

func doctorReport() -> [String: Any] {
    let result = BrewRunner.run(["doctor"], timeout: 180)
    return ["output": result.output, "returncode": NSNumber(value: result.status), "error": NSNull()]
}

func configReport() -> [String: Any] {
    let result = BrewRunner.run(["config"], timeout: 60)
    return ["output": result.output, "error": result.status == 0 ? NSNull() : result.output]
}

func servicesList() -> [String: Any] {
    let result = BrewRunner.run(["services", "list", "--json"], timeout: 60)
    guard result.status == 0, let data = result.output.data(using: .utf8),
          let obj = try? JSONSerialization.jsonObject(with: data) else {
        return ["services": [], "error": result.output]
    }
    let raw = (obj as? [[String: Any]]) ?? ((obj as? [String: Any])?["services"] as? [[String: Any]]) ?? []
    let services = raw.map { item -> [String: Any] in
        ["name": stringValue(item, "name") ?? "", "status": stringValue(item, "status") ?? "", "user": stringValue(item, "user") ?? "", "file": stringValue(item, "file") ?? ""]
    }
    return ["services": services, "error": NSNull()]
}
