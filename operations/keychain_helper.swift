import Foundation
import Security
let service = "com.direct2logbook.local-data-encryption"
let account = NSUserName()
let arguments = CommandLine.arguments
let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                           kSecAttrService as String: service,
                           kSecAttrAccount as String: account]
func fail(_ status: OSStatus) -> Never {
    fputs("Keychain operation failed (OSStatus \(status)).\n", stderr)
    exit(1)
}
if arguments.count == 3 && arguments[1] == "store" {
    let data = try Data(contentsOf: URL(fileURLWithPath: arguments[2]))
    var item = query
    item[kSecValueData as String] = data
    item[kSecAttrLabel as String] = "Direct2Logbook Local Data Encryption"
    let status = SecItemAdd(item as CFDictionary, nil)
    if status == errSecDuplicateItem {
        let update = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if update != errSecSuccess { fail(update) }
    } else if status != errSecSuccess { fail(status) }
    var check = query
    check[kSecReturnData as String] = true
    var value: CFTypeRef?
    let verified = SecItemCopyMatching(check as CFDictionary, &value)
    if verified != errSecSuccess { fail(verified) }
    guard let stored = value as? Data, stored == data else { fail(errSecDecode) }
    print("Stored and verified the local encryption keyring in macOS Keychain.")
} else if arguments.count == 2 && arguments[1] == "read" {
    var check = query
    check[kSecReturnData as String] = true
    var value: CFTypeRef?
    let status = SecItemCopyMatching(check as CFDictionary, &value)
    if status != errSecSuccess { fail(status) }
    guard let stored = value as? Data else { fail(errSecDecode) }
    FileHandle.standardOutput.write(stored)
} else {
    fputs("Usage: d2l-keychain-helper store PRIVATE_KEY_FILE | read\n", stderr)
    exit(2)
}
