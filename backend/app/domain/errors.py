class DocifyError(Exception):
    pass

class AuthError(DocifyError):
    pass

class UserAlreadyExists(DocifyError):
    pass

class UserNotFound(DocifyError):
    pass

class PermissionDenied(DocifyError):
    pass

class DocumentNotFound(DocifyError):
    pass

class DocumentDeleted(DocifyError):
    pass