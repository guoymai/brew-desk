import Foundation
import Darwin
import AppKit

final class BrewServer {
    let token = UUID().uuidString + UUID().uuidString
    private var listenFD: Int32 = -1
    private var port: UInt16 = 0
    private let html: String

    init() {
        let candidates = [
            Bundle.main.resourceURL?.appendingPathComponent("index.html"),
            URL(fileURLWithPath: CommandLine.arguments.first ?? "").deletingLastPathComponent().appendingPathComponent("index.html"),
            URL(fileURLWithPath: FileManager.default.currentDirectoryPath).appendingPathComponent("index.html"),
        ]
        var loaded = "<!doctype html><title>Brew Desk</title><p>index.html missing</p>"
        for url in candidates.compactMap({ $0 }) {
            if let text = try? String(contentsOf: url, encoding: .utf8) { loaded = text; break }
        }
        html = loaded
    }

    func bringToFront() {
        guard let url = URL(string: "http://127.0.0.1:\(port)") else { return }
        NSWorkspace.shared.open(url)
    }

    func start() throws -> URL {
        listenFD = socket(AF_INET, SOCK_STREAM, 0)
        guard listenFD >= 0 else { throw NSError(domain: "socket", code: 1) }
        var yes: Int32 = 1
        setsockopt(listenFD, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        addr.sin_port = 0
        let bindResult = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
                Darwin.bind(listenFD, sa, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindResult == 0 else { throw NSError(domain: "bind", code: Int(errno)) }
        var actual = sockaddr_in()
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        getsockname(listenFD, withUnsafeMutablePointer(to: &actual) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { $0 } }, &len)
        port = actual.sin_port.bigEndian
        guard listen(listenFD, 32) == 0 else { throw NSError(domain: "listen", code: Int(errno)) }

        DispatchQueue.global(qos: .userInitiated).async {
            while true {
                let client = Darwin.accept(self.listenFD, nil, nil)
                if client < 0 { continue }
                DispatchQueue.global().async { self.handle(client: client) }
            }
        }
        return URL(string: "http://127.0.0.1:\(port)")!
    }

    func handle(client: Int32) {
        var request = Data()
        var buffer = [UInt8](repeating: 0, count: 8192)
        var contentLength = 0
        var parsedHeader = false
        while true {
            let n = Darwin.read(client, &buffer, buffer.count)
            if n <= 0 { break }
            request.append(contentsOf: buffer[0..<n])
            if !parsedHeader, let headerEnd = findHeaderEnd(request) {
                parsedHeader = true
                let headerData = request.subdata(in: 0..<headerEnd)
                contentLength = parseContentLength(from: String(data: headerData, encoding: .utf8) ?? "")
            }
            if parsedHeader && request.count >= findHeaderEnd(request)! + 4 + contentLength { break }
        }
        defer { close(client) }
        guard let raw = String(data: request, encoding: .utf8),
              let headerEnd = findHeaderEnd(request) else { return }
        let header = String(raw.prefix(headerEnd))
        let lines = header.split(separator: "\r\n", omittingEmptySubsequences: false)
        guard let requestLine = lines.first else { return }
        let parts = requestLine.split(separator: " ")
        guard parts.count >= 2 else { return }
        let method = String(parts[0])
        let pathWithQuery = String(parts[1])
        let path = pathWithQuery.split(separator: "?", maxSplits: 1).first.map(String.init) ?? pathWithQuery
        let query = pathWithQuery.split(separator: "?", maxSplits: 1).count > 1 ? String(pathWithQuery.split(separator: "?", maxSplits: 1)[1]) : ""
        let headers = parseHeaders(header)
        let bodyStart = headerEnd + 4
        let body = bodyStart < request.count ? request.subdata(in: bodyStart..<request.count) : Data()

        let (status, contentType, payload): (Int32, String, Data)
        if method == "GET" {
            (status, contentType, payload) = handleGet(path: path, query: query, headers: headers)
        } else if method == "POST" {
            (status, contentType, payload) = handlePost(path: path, headers: headers, body: body)
        } else {
            (status, contentType, payload) = (405, "application/json; charset=utf-8", jsonData(["error": "method not allowed"]))
        }
        send(client: client, status: status, contentType: contentType, body: payload)
    }

    func findHeaderEnd(_ data: Data) -> Int? {
        let bytes = [UInt8](data)
        for i in 0..<(bytes.count - 3) where bytes[i] == 13 && bytes[i+1] == 10 && bytes[i+2] == 13 && bytes[i+3] == 10 {
            return i
        }
        return nil
    }

    func parseContentLength(from header: String) -> Int {
        for line in header.split(separator: "\r\n") {
            let parts = line.split(separator: ":", maxSplits: 1)
            if parts.count == 2, parts[0].lowercased() == "content-length" {
                return Int(parts[1].trimmingCharacters(in: .whitespaces)) ?? 0
            }
        }
        return 0
    }

    func parseHeaders(_ header: String) -> [String: String] {
        var result: [String: String] = [:]
        for line in header.split(separator: "\r\n").dropFirst() {
            let parts = line.split(separator: ":", maxSplits: 1)
            if parts.count == 2 {
                result[parts[0].lowercased()] = parts[1].trimmingCharacters(in: .whitespaces)
            }
        }
        return result
    }

    func send(client: Int32, status: Int32, contentType: String, body: Data) {
        let reason = status == 200 ? "OK" : status == 403 ? "Forbidden" : status == 404 ? "Not Found" : status == 400 ? "Bad Request" : "Error"
        var header = "HTTP/1.1 \(status) \(reason)\r\nContent-Type: \(contentType)\r\nContent-Length: \(body.count)\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n"
        header.withUTF8 { buf in
            _ = buf.withUnsafeBytes { raw in Darwin.write(client, raw.baseAddress, buf.count) }
        }
        body.withUnsafeBytes { raw in
            _ = Darwin.write(client, raw.baseAddress, body.count)
        }
    }

    func jsonData(_ obj: Any) -> Data {
        (try? JSONSerialization.data(withJSONObject: obj, options: [])) ?? Data("{}".utf8)
    }

    func jsonResponse(_ obj: Any) -> (Int32, String, Data) {
        (200, "application/json; charset=utf-8", jsonData(obj))
    }

    func htmlResponse() -> (Int32, String, Data) {
        let replaced = html.replacingOccurrences(of: "__CSRF_TOKEN__", with: token)
        return (200, "text/html; charset=utf-8", Data(replaced.utf8))
    }

    func authorized(_ headers: [String: String]) -> Bool {
        if headers["x-brew-desk-token"] != token { return false }
        if let origin = headers["origin"] {
            let host = headers["host"] ?? ""
            if origin != "http://\(host)" { return false }
        }
        return true
    }

    func queryValue(_ query: String, _ key: String) -> String {
        for pair in query.split(separator: "&") {
            let kv = pair.split(separator: "=", maxSplits: 1)
            if kv.count == 2, String(kv[0]) == key {
                return String(kv[1]).removingPercentEncoding ?? ""
            }
        }
        return ""
    }

    func validName(_ name: String) -> Bool {
        guard !name.isEmpty, !name.hasPrefix("-") else { return false }
        let pattern = #"^[A-Za-z0-9._@+\-]+$"#
        return NSPredicate(format: "SELF MATCHES %@", pattern).evaluate(with: name)
    }
}
