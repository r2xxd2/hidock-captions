"""Store the Soniox credential in the macOS login Keychain."""

from Foundation import NSData
from Security import (
    SecItemAdd,
    SecItemCopyMatching,
    SecItemDelete,
    SecItemUpdate,
    errSecAuthFailed,
    errSecDuplicateItem,
    errSecInteractionNotAllowed,
    errSecItemNotFound,
    errSecSuccess,
    errSecUserCanceled,
    kSecAttrAccount,
    kSecAttrService,
    kSecClass,
    kSecClassGenericPassword,
    kSecReturnAttributes,
    kSecReturnData,
    kSecValueData,
)


class KeychainError(Exception):
    pass


def check_status(status):
    if status == errSecSuccess:
        return
    if status in (errSecAuthFailed, errSecInteractionNotAllowed, errSecUserCanceled):
        raise KeychainError("macOS denied Keychain access. Unlock your login keychain or allow access, then retry.")
    raise KeychainError(f"Could not access the Soniox key in macOS Keychain (error {status}).")


class SonioxKeychain:
    # Reuse credentials written under the original service name.
    def __init__(self, service="HiDock Captions"):
        self.item = {
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: service,
            kSecAttrAccount: "Soniox API key",
        }

    def exists(self):
        status, _ = SecItemCopyMatching(self.item | {kSecReturnAttributes: True}, None)
        if status == errSecItemNotFound:
            return False
        check_status(status)
        return True

    def read(self):
        status, data = SecItemCopyMatching(self.item | {kSecReturnData: True}, None)
        if status == errSecItemNotFound:
            return None
        check_status(status)
        return bytes(data).decode("ascii")

    def save(self, key):
        value = key.encode("ascii")
        attributes = {kSecValueData: NSData.dataWithBytes_length_(value, len(value))}
        status, _ = SecItemAdd(self.item | attributes, None)
        if status == errSecDuplicateItem:
            status = SecItemUpdate(self.item, attributes)
        check_status(status)

    def delete(self):
        status = SecItemDelete(self.item)
        if status != errSecItemNotFound:
            check_status(status)
