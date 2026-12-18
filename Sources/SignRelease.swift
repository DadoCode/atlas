import Foundation
import CryptoKit
// Used on the protected GitHub Actions runner. Do NOT print the signing key.
guard CommandLine.arguments.count == 3,
      let encoded = ProcessInfo.processInfo.environment["ATLAS_SIGNING_KEY_BASE64"],
      let bytes = Data(base64Encoded: encoded), bytes.count == 32 else {
    fputs("Missing or invalid ATLAS_SIGNING_KEY_BASE64 secret. Not releasing.\n", stderr)
    exit(1)
}
let key = try Curve25519.Signing.PrivateKey(rawRepresentation: bytes)
let archive = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
let signature = try key.signature(for: archive)
guard signature.count == 64 else { fatalError("Invalid Ed25519 signature length") }
try signature.write(to: URL(fileURLWithPath: CommandLine.arguments[2]), options: .atomic)
print("Signed archive: Ed25519 detached signature generated")