import Cocoa
import Foundation
import CryptoKit
import WebKit
import UniformTypeIdentifiers

// Atlas native macOS shell. All workspace records are persisted by the local
// Python/SQLite service under ~/.atlas. This window doesn't require Chrome.
final class AtlasApp: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var server: Process?
    private var serverPipe: Pipe?
    private var serverOutput = Data()
    private var isQuitting = false
    private var didLoad = false
    private var localURL: URL?
    private var terminationPending = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        configureMenu()
        createWindow()
        startLocalServer()
        NSApp.activate(ignoringOtherApps: true)
        scheduleAutomaticUpdateCheck()
        // Repeat once a day when Atlas stays open for several days.
        Timer.scheduledTimer(withTimeInterval: 24 * 60 * 60, repeats: true) { [weak self] _ in
            self?.checkForUpdates(manual: false)
        }
    }

    private func configureMenu() {
        let menu = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu(title: "Atlas")
        let about = NSMenuItem(title: "About Atlas", action: #selector(aboutAtlas(_:)), keyEquivalent: "")
        about.target = self
        appMenu.addItem(about)
        appMenu.addItem(.separator())
        let check = NSMenuItem(title: "Check for Updates…", action: #selector(checkForUpdatesFromMenu(_:)), keyEquivalent: "u")
        check.target = self
        appMenu.addItem(check)
        let status = NSMenuItem(title: "Last Update Status…", action: #selector(showLastUpdateStatus(_:)), keyEquivalent: "")
        status.target = self
        appMenu.addItem(status)
        appMenu.addItem(.separator())
        appMenu.addItem(NSMenuItem(title: "Quit Atlas", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))
        appItem.submenu = appMenu
        menu.addItem(appItem)

        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(NSMenuItem(title: "Undo", action: Selector(("undo:")), keyEquivalent: "z"))
        editMenu.addItem(NSMenuItem(title: "Redo", action: Selector(("redo:")), keyEquivalent: "Z"))
        editMenu.addItem(.separator())
        editMenu.addItem(NSMenuItem(title: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x"))
        editMenu.addItem(NSMenuItem(title: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c"))
        editMenu.addItem(NSMenuItem(title: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v"))
        editMenu.addItem(NSMenuItem(title: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a"))
        editItem.submenu = editMenu
        menu.addItem(editItem)

        let viewItem = NSMenuItem()
        let viewMenu = NSMenu(title: "View")
        let reload = NSMenuItem(title: "Reload Atlas", action: #selector(reloadAtlas(_:)), keyEquivalent: "r")
        reload.target = self
        viewMenu.addItem(reload)
        viewItem.submenu = viewMenu
        menu.addItem(viewItem)
        NSApp.mainMenu = menu
    }

    @objc private func reloadAtlas(_ sender: Any?) {
        guard let url = localURL else { return }
        webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
    }

    private func createWindow() {
        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "atlasExport")
        config.userContentController.add(self, name: "atlasImport")
        config.userContentController.add(self, name: "atlasOpenAttachment")
        config.userContentController.add(self, name: "atlasRevealBackups")
        // Persistent local WebKit storage is used for UI preferences and themes.
        config.websiteDataStore = .default()
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        webView = web

        let w = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 850),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        w.title = "Atlas"
        w.minSize = NSSize(width: 850, height: 600)
        w.center()
        w.contentView = web
        w.makeKeyAndOrderFront(nil)
        window = w
        web.loadHTMLString("""
            <html><meta name="viewport" content="width=device-width, initial-scale=1"/>
            <body style="margin:0;background:#f7f5f0;color:#353632;font:14px -apple-system, sans-serif;display:grid;place-items:center;height:100vh">
            Opening your workspace…</body></html>
            """, baseURL: nil)
    }

    // File access is initiated by the user, with a native macOS file panel.
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame,
              message.frameInfo.securityOrigin.host == "127.0.0.1",
              localURL != nil else { return }
        if message.name == "atlasRevealBackups" {
            let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".atlas/backups", isDirectory: true)
            NSWorkspace.shared.open(folder)
            return
        }
        if message.name == "atlasOpenAttachment", let id = message.body as? String {
            guard id.range(of: "^[0-9a-f]{32}$", options: .regularExpression) != nil else { return }
            let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".atlas/attachments", isDirectory: true)
            guard let files = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.isRegularFileKey, .isSymbolicLinkKey]),
                  let match = files.first(where: { $0.lastPathComponent.hasPrefix(id + "-") }) else { return }
            let keys = try? match.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
            guard keys?.isRegularFile == true, keys?.isSymbolicLink != true else { return }
            NSWorkspace.shared.open(match)
            return
        }
        if message.name == "atlasExport", let payload = message.body as? String {
            guard payload.utf8.count < 50_000_000 else {
                webView.evaluateJavaScript("window.atlasExportFinished(false)") { _, _ in }
                return
            }
            let panel = NSSavePanel()
            panel.nameFieldStringValue = "atlas-data.json"
            panel.allowedContentTypes = [.json]
            panel.canCreateDirectories = true
            panel.beginSheetModal(for: window) { [weak self] response in
                let saved: Bool
                if response == .OK, let url = panel.url {
                    saved = (try? payload.write(to: url, atomically: true, encoding: .utf8)) != nil
                } else {
                    saved = false
                }
                self?.webView.evaluateJavaScript("window.atlasExportFinished(\(saved ? "true" : "false"))") { _, _ in }
            }
        } else if message.name == "atlasImport" {
            let panel = NSOpenPanel()
            panel.allowedContentTypes = [.json]
            panel.allowsMultipleSelection = false
            panel.canChooseDirectories = false
            panel.beginSheetModal(for: window) { [weak self] response in
                guard response == .OK, let url = panel.url, let self = self else { return }
                guard let contents = try? String(contentsOf: url, encoding: .utf8),
                      contents.utf8.count < 50_000_000 else {
                    self.showUpdateMessage("Import failed", "Choose a JSON workspace under 50 MB.")
                    return
                }
                self.webView.callAsyncJavaScript(
                    "return await window.atlasImportData(fileText)",
                    arguments: ["fileText": contents], in: nil, in: .page
                ) { [weak self] result in
                    if case .failure = result {
                        self?.showUpdateMessage("Import failed", "Atlas could not read the selected JSON file.")
                    }
                }
            }
        }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        // Web file inputs are also used for wallpapers and project attachments.
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    private func availablePython() -> String? {
        // A downloaded ready-built app cannot contain the build machine's Python path.
        // Prefer the existing user's interpreter, then inspect common local Python 3 paths.
        var candidates: [String] = []
        if let pathFile = Bundle.main.url(forResource: "python-path", withExtension: "txt"),
           let stored = try? String(contentsOf: pathFile, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines) {
            candidates.append(stored)
        }
        candidates += [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
            "/usr/bin/python3"
        ]
        return candidates.first(where: { !$0.isEmpty && FileManager.default.isExecutableFile(atPath: $0) })
    }

    private func startLocalServer() {
        guard let script = Bundle.main.url(forResource: "start", withExtension: "py"),
              let pythonPath = availablePython()
        else {
            showError("Python 3 could not be found. Re-run the Atlas installer after installing Python 3.")
            return
        }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: pythonPath)
        process.arguments = [script.path, "--no-browser", "--port", "0"]
        process.currentDirectoryURL = Bundle.main.resourceURL
        let output = Pipe()
        process.standardOutput = output
        process.standardError = output
        server = process
        serverPipe = output
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let incoming = handle.availableData
            if incoming.isEmpty { handle.readabilityHandler = nil; return }
            DispatchQueue.main.async { [weak self] in
                self?.consumeOutput(incoming)
            }
        }
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { [weak self] in
                guard let self = self, !self.isQuitting, !self.didLoad else { return }
                self.showError("The local Atlas database service stopped. Your existing data has not been deleted. Try reinstalling Atlas or check ~/.atlas for your files.")
            }
        }

        do {
            try process.run()
            DispatchQueue.main.asyncAfter(deadline: .now() + 15) { [weak self] in
                guard let self = self, !self.didLoad, !self.isQuitting, self.server?.isRunning == true else { return }
                self.showError("Atlas's local service has not started. Close any older Atlas terminals and launch Atlas again.")
            }
        } catch {
            showError("Unable to start the local service: \(error.localizedDescription)")
        }
    }

    private func consumeOutput(_ chunk: Data) {
        serverOutput.append(chunk)
        while let newline = serverOutput.firstIndex(of: 10) {
            let lineData = serverOutput.prefix(upTo: newline)
            serverOutput.removeSubrange(...newline)
            guard let line = String(data: lineData, encoding: .utf8) else { continue }
            if line.hasPrefix("Atlas running at ") {
                let address = String(line.dropFirst("Atlas running at ".count)).trimmingCharacters(in: .whitespacesAndNewlines)
                guard let url = URL(string: address), url.host == "127.0.0.1", url.scheme == "http" else { continue }
                localURL = url
                didLoad = true
                webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
            }
        }
    }

    private func showError(_ message: String) {
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Atlas could not open"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }

    // WebKit should never turn an external URL into an in-app destination.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if url.scheme == "about" { decisionHandler(.allow); return }
        if url.host == "127.0.0.1" && url.port == localURL?.port && url.scheme == "http" {
            decisionHandler(.allow)
            return
        }
        if ["https", "http"].contains(url.scheme?.lowercased() ?? "") && action.navigationType == .linkActivated {
            NSWorkspace.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url, action.navigationType == .linkActivated,
           ["https", "http"].contains(url.scheme?.lowercased() ?? "") {
            NSWorkspace.shared.open(url)
        }
        return nil
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        showError("Could not load the local Atlas page: \(error.localizedDescription)")
    }

    // Updates are fetched only from a configured public GitHub Releases repository.
    // No workspace content, identifiers, or credentials are included in these requests.
    private let lastUpdateCheckPreference = "atlas.lastUpdateCheck"
    private let defaultUpdateRepository = "DadoCode/atlas"
    // Full signed Mac app bundles install without compiling Swift on the user’s laptop.
    private let assetFilename = "atlas-app.zip"
    // This Ed25519 key is built into Atlas. The corresponding PRIVATE key is stored
    // only in the protected GitHub Actions signing secret, never in this repository.
    private let signingPublicKeyBase64 = "Gm1dgbLf6E108QV8a0VGHdvIUPAUL42+Gd8bSRh5GjM="
    private var isCheckingForUpdates = false
    private var isInstallingUpdate = false

    private struct Release: Decodable {
        let tag_name: String
        let body: String?
        let assets: [ReleaseAsset]
    }

    private struct ReleaseAsset: Decodable {
        let name: String
        let browser_download_url: URL
        let size: Int
        let digest: String?
    }

    private func configuredUpdateRepository() -> String { defaultUpdateRepository }

    private func validRepository(_ repository: String) -> Bool {
        // The app intentionally trusts one fixed software publisher.
        repository == defaultUpdateRepository
    }

    private func validAssetURL(_ asset: ReleaseAsset, repo: String, expectedName: String) -> Bool {
        asset.name == expectedName && asset.browser_download_url.scheme == "https" &&
        asset.browser_download_url.host == "github.com" &&
        asset.browser_download_url.path.hasPrefix("/\(repo)/releases/download/")
    }

    private func versionNumbers(_ version: String) -> [Int]? {
        let plain = version.hasPrefix("v") ? String(version.dropFirst()) : version
        let components = plain.split(separator: ".", omittingEmptySubsequences: false)
        guard components.count == 3 else { return nil }
        let values = components.compactMap { Int($0) }
        guard values.count == 3, values.allSatisfy({ $0 >= 0 && $0 < 10000 }) else { return nil }
        return values
    }

    private func isNewerVersion(_ candidate: String) -> Bool {
        let current = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.0.0"
        guard let next = versionNumbers(candidate), let installed = versionNumbers(current) else { return false }
        for index in 0..<3 {
            if next[index] != installed[index] { return next[index] > installed[index] }
        }
        return false
    }

    @objc private func aboutAtlas(_ sender: Any?) {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "unknown"
        let alert = NSAlert()
        alert.messageText = "Atlas for Mac · \(version)"
        alert.informativeText = "Your private workspace stays on this Mac under ~/.atlas. Atlas checks only the public software release feed for updates."
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }

    @objc private func showLastUpdateStatus(_ sender: Any?) {
        let root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".atlas/updates", isDirectory: true)
        let statusURL = root.appendingPathComponent("last-update-status.txt")
        let logURL = root.appendingPathComponent("last-update.log")
        let status = ((try? String(contentsOf: statusURL, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)) ?? "No update has run yet."
        let log = (try? String(contentsOf: logURL, encoding: .utf8)) ?? ""
        let tail = log.split(separator: "\n", omittingEmptySubsequences: false).suffix(9).joined(separator: "\n")
        let message = status + (tail.isEmpty ? "" : "\n\nLatest update log:\n" + tail)
        showUpdateMessage("Atlas update status", String(message.prefix(1500)))
    }

    @objc private func checkForUpdatesFromMenu(_ sender: Any?) {
        checkForUpdates(manual: true)
    }

    private func showUpdateMessage(_ title: String, _ description: String) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = description
        alert.addButton(withTitle: "OK")
        alert.runModal()
    }

    private func scheduleAutomaticUpdateCheck() {
        let lastCheck = UserDefaults.standard.object(forKey: lastUpdateCheckPreference) as? Date ?? .distantPast
        guard Date().timeIntervalSince(lastCheck) > 24 * 60 * 60 else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 10) { [weak self] in
            self?.checkForUpdates(manual: false)
        }
    }

    private func checkForUpdates(manual: Bool) {
        guard !isCheckingForUpdates && !isInstallingUpdate else { return }
        let repository = configuredUpdateRepository()
        guard validRepository(repository), let url = URL(string: "https://api.github.com/repos/\(repository)/releases/latest") else {
            if manual { showUpdateMessage("Update source not configured", "Choose Atlas > Set Update Source to select a software releases repository.") }
            return
        }
        isCheckingForUpdates = true
        var request = URLRequest(url: url)
        request.timeoutInterval = 15
        request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        request.setValue("Atlas-Updater", forHTTPHeaderField: "User-Agent")
        URLSession.shared.dataTask(with: request) { [weak self] data, response, error in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.isCheckingForUpdates = false
                if let error = error {
                    if manual { self.showUpdateMessage("Could not check for updates", error.localizedDescription) }
                    return
                }
                guard let http = response as? HTTPURLResponse, http.statusCode == 200, let data = data,
                      let release = try? JSONDecoder().decode(Release.self, from: data) else {
                    if manual {
                        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
                        let explanation = code == 404
                            ? "There are no public Atlas releases yet. The app is ready, but the software release repository must be created and published first."
                            : "GitHub returned HTTP \(code). Check your update source and internet connection."
                        self.showUpdateMessage("No release feed available", explanation)
                    }
                    return
                }
                UserDefaults.standard.set(Date(), forKey: self.lastUpdateCheckPreference)
                guard self.isNewerVersion(release.tag_name) else {
                    if manual { self.showUpdateMessage("Atlas is up to date", "You already have the latest published version.") }
                    return
                }
                guard let asset = release.assets.first(where: { $0.name == self.assetFilename }),
                      let signatureAsset = release.assets.first(where: { $0.name == self.assetFilename + ".sig" }),
                      asset.size > 0, asset.size <= 120_000_000,
                      signatureAsset.size == 64,
                      let digest = asset.digest, digest.range(of: "^sha256:[a-fA-F0-9]{64}$", options: .regularExpression) != nil,
                      self.validAssetURL(asset, repo: repository, expectedName: self.assetFilename),
                      self.validAssetURL(signatureAsset, repo: repository, expectedName: self.assetFilename + ".sig") else {
                    if manual { self.showUpdateMessage("Update not installable", "The release is missing its required signed archive or SHA-256 digest. Atlas has not changed anything.") }
                    return
                }
                self.offerUpdate(release, asset: asset, signatureAsset: signatureAsset, expectedDigest: String(digest.dropFirst(7)).lowercased())
            }
        }.resume()
    }

    private func offerUpdate(_ release: Release, asset: ReleaseAsset, signatureAsset: ReleaseAsset, expectedDigest: String) {
        guard !isInstallingUpdate else { return }
        let alert = NSAlert()
        alert.messageText = "Atlas \(release.tag_name) is available"
        // GitHub's generated notes contain long PR URLs, which make NSAlert enormous.
        // Keep the dialog readable and show the full notes on the GitHub release page.
        let notes = release.body ?? ""
        let headlines = notes.components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { $0.hasPrefix("* ") || $0.hasPrefix("- ") }
            .prefix(4)
            .map { line -> String in
                let noAuthor = line.components(separatedBy: " by @").first ?? line
                let withoutLink = noAuthor.components(separatedBy: "http").first ?? noAuthor
                return String(withoutLink.prefix(90))
            }
        let preview = headlines.isEmpty ? "A new software version is ready." : headlines.joined(separator: "\n")
        alert.informativeText = preview + "\n\nAtlas will close while the update installs, then reopen. Your workspace remains in ~/.atlas."
        alert.addButton(withTitle: "Update & Restart")
        alert.addButton(withTitle: "Later")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        downloadAndStageUpdate(release.tag_name, asset: asset, signatureAsset: signatureAsset, expectedDigest: expectedDigest)
    }

    private func finishUpdateDownload(_ updateZip: URL?, error: String?) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.isInstallingUpdate = false
            if let staged = updateZip,
               let version = self.pendingUpdateVersion {
                self.pendingUpdateVersion = nil
                self.launchUpdateInstaller(staged, newVersion: version)
            } else {
                self.pendingUpdateVersion = nil
                self.showUpdateMessage("Could not install the update", error ?? "Unknown download failure")
            }
        }
    }

    private var pendingUpdateVersion: String?

    private func downloadAndStageUpdate(_ version: String, asset: ReleaseAsset, signatureAsset: ReleaseAsset, expectedDigest: String) {
        isInstallingUpdate = true
        pendingUpdateVersion = version
        var request = URLRequest(url: asset.browser_download_url)
        request.timeoutInterval = 120
        request.setValue("Atlas-Updater", forHTTPHeaderField: "User-Agent")
        URLSession.shared.downloadTask(with: request) { [weak self] temporaryURL, response, error in
            guard let self = self else { return }
            if let error = error { self.finishUpdateDownload(nil, error: error.localizedDescription); return }
            guard let http = response as? HTTPURLResponse, http.statusCode == 200, let temporaryURL = temporaryURL else {
                self.finishUpdateDownload(nil, error: "The update download failed."); return
            }
            do {
                let bytes = try Data(contentsOf: temporaryURL)
                guard bytes.count <= 120_000_000 && bytes.count == asset.size else { throw NSError(domain: "AtlasUpdate", code: 1, userInfo: [NSLocalizedDescriptionKey: "Unexpected archive size."]) }
                let hash = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
                guard hash == expectedDigest else { throw NSError(domain: "AtlasUpdate", code: 2, userInfo: [NSLocalizedDescriptionKey: "SHA-256 mismatch."]) }
                var sigRequest = URLRequest(url: signatureAsset.browser_download_url)
                sigRequest.timeoutInterval = 30
                sigRequest.setValue("Atlas-Updater", forHTTPHeaderField: "User-Agent")
                URLSession.shared.dataTask(with: sigRequest) { [weak self] sigData, sigResponse, sigError in
                    guard let self = self else { return }
                    guard sigError == nil,
                          let sigHTTP = sigResponse as? HTTPURLResponse, sigHTTP.statusCode == 200,
                          let signature = sigData, signature.count == 64,
                          let keyBytes = Data(base64Encoded: self.signingPublicKeyBase64),
                          let key = try? Curve25519.Signing.PublicKey(rawRepresentation: keyBytes),
                          key.isValidSignature(signature, for: bytes) else {
                        self.finishUpdateDownload(nil, error: "Atlas release signature verification failed. No update installed.")
                        return
                    }
                    do {
                        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("atlas-update-\(UUID().uuidString)", isDirectory: true)
                        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: folder.path)
                        let destination = folder.appendingPathComponent("atlas-app.zip")
                        try bytes.write(to: destination, options: .atomic)
                        self.finishUpdateDownload(destination, error: nil)
                    } catch { self.finishUpdateDownload(nil, error: error.localizedDescription) }
                }.resume()
            } catch { self.finishUpdateDownload(nil, error: error.localizedDescription) }
        }.resume()
    }

    private func launchUpdateInstaller(_ updateZip: URL, newVersion: String) {
        guard let resourceScript = Bundle.main.url(forResource: "apply-prebuilt-update", withExtension: "sh"),
              let numbers = versionNumbers(newVersion) else {
            showUpdateMessage("Update helper is missing", "This Atlas installation needs the signed app updater. No data has been changed.")
            return
        }
        do {
            let helper = updateZip.deletingLastPathComponent().appendingPathComponent("apply-prebuilt-update.sh")
            try FileManager.default.copyItem(at: resourceScript, to: helper)
            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/bin/bash")
            process.arguments = [helper.path, updateZip.path, numbers.map(String.init).joined(separator: "."), String(ProcessInfo.processInfo.processIdentifier), Bundle.main.bundlePath]
            process.standardInput = FileHandle.nullDevice
            process.standardOutput = FileHandle.nullDevice
            process.standardError = FileHandle.nullDevice
            try process.run()
            NSApp.terminate(nil)
        } catch {
            showUpdateMessage("Could not start the installer", error.localizedDescription)
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    // Do not kill the local service while a debounced keystroke or queued save is pending.
    // AppKit waits for the JS save promise before terminating; a failed/timed-out save blocks quit.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if terminationPending { return .terminateLater }
        guard didLoad, server?.isRunning == true else { return .terminateNow }
        terminationPending = true
        var settled = false
        let deadline = DispatchWorkItem { [weak self] in
            guard let self = self, !settled else { return }
            settled = true
            self.terminationPending = false
            sender.reply(toApplicationShouldTerminate: false)
            self.showUpdateMessage("Save not confirmed", "Atlas could not confirm your last edits were saved. Leave the app open, export a workspace backup, and try quitting again.")
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 3, execute: deadline)
        webView.callAsyncJavaScript("return await flushSave();", arguments: [:], in: nil, in: .page) { [weak self] result in
            DispatchQueue.main.async {
                guard let self = self, !settled else { return }
                settled = true
                deadline.cancel()
                switch result {
                case .success(let value):
                    if let saved = value as? Bool, saved {
                        sender.reply(toApplicationShouldTerminate: true)
                    } else {
                        self.terminationPending = false
                        sender.reply(toApplicationShouldTerminate: false)
                        self.showUpdateMessage("Save not confirmed", "Your edits could not be saved. Atlas will remain open so you can export your workspace or retry.")
                    }
                case .failure(_):
                    self.terminationPending = false
                    sender.reply(toApplicationShouldTerminate: false)
                    self.showUpdateMessage("Save not confirmed", "Atlas couldn't finish its pending save. The app will remain open.")
                }
            }
        }
        return .terminateLater
    }

    func applicationWillTerminate(_ notification: Notification) {
        isQuitting = true
        serverPipe?.fileHandleForReading.readabilityHandler = nil
        if let process = server, process.isRunning { process.terminate() }
    }
}

let app = NSApplication.shared
let atlas = AtlasApp()
app.delegate = atlas
app.run()