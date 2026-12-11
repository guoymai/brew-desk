import Foundation

extension BrewServer {
    func handleGet(path: String, query: String, headers: [String: String]) -> (Int32, String, Data) {
        switch path {
        case "/":
            return htmlResponse()
        case "/api/token":
            return jsonResponse(["token": token])
        case "/api/packages":
            return jsonResponse(buildPackages())
        case "/api/search":
            return jsonResponse(searchPackages(queryValue(query, "q")))
        case "/api/doctor":
            return jsonResponse(doctorReport())
        case "/api/config":
            return jsonResponse(configReport())
        case "/api/services":
            return jsonResponse(servicesList())
        case "/api/cleanup/preview":
            return jsonResponse(cleanupPreview())
        case "/api/autoremove/preview":
            return jsonResponse(autoremovePreview())
        case "/api/package-detail":
            let name = queryValue(query, "name")
            let kind = queryValue(query, "kind")
            if !validName(name) || (kind != "formula" && kind != "cask") { return (400, "application/json; charset=utf-8", jsonData(["error": "invalid request"])) }
            return jsonResponse(packageDetail(name: name, kind: kind))
        default:
            if path.hasPrefix("/api/task/") {
                let id = String(path.dropFirst("/api/task/".count))
                let since = Int(queryValue(query, "since")) ?? 0
                guard let task = TaskManager.shared.get(id) else { return (404, "application/json; charset=utf-8", jsonData(["error": "not found"])) }
                return jsonResponse(task.snapshot(since: since))
            }
            return htmlResponse()
        }
    }

    func handlePost(path: String, headers: [String: String], body: Data) -> (Int32, String, Data) {
        guard authorized(headers) else { return (403, "application/json; charset=utf-8", jsonData(["error": "forbidden"])) }
        var payload: [String: Any] = [:]
        if !body.isEmpty {
            if body.count > 65536 { return (400, "application/json; charset=utf-8", jsonData(["error": "body too large"])) }
            if let obj = try? JSONSerialization.jsonObject(with: body), let dict = obj as? [String: Any] { payload = dict }
            else { return (400, "application/json; charset=utf-8", jsonData(["error": "invalid JSON"])) }
        }

        switch path {
        case "/api/update":
            return taskResponse(TaskManager.shared.start(["update"]))
        case "/api/upgrade":
            guard let names = payload["names"] as? [String], let kind = payload["kind"] as? String,
                  (kind == "formula" || kind == "cask"), !names.isEmpty, names.allSatisfy(validName) else {
                return badRequest()
            }
            let flag = kind == "cask" ? "--cask" : "--formula"
            return taskResponse(TaskManager.shared.start(["upgrade", flag, "--"] + names))
        case "/api/install":
            guard let name = payload["name"] as? String, let kind = payload["kind"] as? String,
                  (kind == "formula" || kind == "cask"), validName(name) else { return badRequest() }
            let flag = kind == "cask" ? "--cask" : "--formula"
            return taskResponse(TaskManager.shared.start(["install", flag, "--", name]))
        case "/api/uninstall":
            guard let name = payload["name"] as? String, let kind = payload["kind"] as? String,
                  (kind == "formula" || kind == "cask"), validName(name) else { return badRequest() }
            var args = ["uninstall", kind == "cask" ? "--cask" : "--formula"]
            if let zap = payload["zap"] as? Bool, zap, kind == "cask" { args.append("--zap") }
            args += ["--", name]
            return taskResponse(TaskManager.shared.start(args))
        case "/api/cleanup":
            return taskResponse(TaskManager.shared.start(["cleanup"]))
        case "/api/pin":
            guard let name = payload["name"] as? String, let kind = payload["kind"] as? String,
                  let pinned = payload["pinned"] as? Bool, (kind == "formula" || kind == "cask"), validName(name) else { return badRequest() }
            let verb = pinned ? "pin" : "unpin"
            let flag = kind == "cask" ? "--cask" : "--formula"
            return taskResponse(TaskManager.shared.start([verb, flag, "--", name]))
        case "/api/autoremove":
            return taskResponse(TaskManager.shared.start(["autoremove"]))
        case "/api/service":
            guard let name = payload["name"] as? String, let action = payload["action"] as? String,
                  ["start", "stop", "restart"].contains(action), validName(name) else { return badRequest() }
            return taskResponse(TaskManager.shared.start(["services", action, "--", name]))
        case "/api/reinstall":
            guard let name = payload["name"] as? String, let kind = payload["kind"] as? String,
                  (kind == "formula" || kind == "cask"), validName(name) else { return badRequest() }
            let flag = kind == "cask" ? "--cask" : "--formula"
            return taskResponse(TaskManager.shared.start(["reinstall", flag, "--", name]))
        default:
            return (404, "application/json; charset=utf-8", jsonData(["error": "not found"]))
        }
    }

    private func badRequest() -> (Int32, String, Data) {
        (400, "application/json; charset=utf-8", jsonData(["error": "invalid request"]))
    }

    private func taskResponse(_ task: BrewTask) -> (Int32, String, Data) {
        jsonResponse(["task_id": task.id, "status": "running"])
    }
}
