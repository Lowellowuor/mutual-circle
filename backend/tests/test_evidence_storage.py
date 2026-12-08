"""Storage backend tests. No external S3 needed."""
import pathlib
import tempfile

from mtc.storage.backends import LocalBackend, S3Backend, make_storage_key


class FakeS3:
    def __init__(self):
        self.storage, self.calls = {}, []
    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.calls.append(("put", Bucket, Key)); self.storage[(Bucket, Key)] = Body
    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://fake/{Params['Bucket']}/{Params['Key']}?exp={ExpiresIn}"
    def delete_object(self, Bucket, Key):
        self.storage.pop((Bucket, Key), None)


def test_key_structure():
    k = make_storage_key("abc", "jpg")
    assert k.startswith("evidence/abc/") and k.endswith(".jpg")
    assert k != make_storage_key("abc", "jpg")


def test_key_rejects_traversal():
    assert make_storage_key("abc", "../../x").endswith(".bin")


def test_key_long_suffix():
    assert make_storage_key("abc", "verylongext").endswith(".bin")


def test_local_roundtrip():
    with tempfile.TemporaryDirectory() as tmp:
        b = LocalBackend(pathlib.Path(tmp))
        b.upload(b"data", "evidence/r/x.jpg")
        assert (pathlib.Path(tmp) / "evidence/r/x.jpg").read_bytes() == b"data"
        assert b.signed_url("evidence/r/x.jpg").startswith("file://")
        b.delete("evidence/r/x.jpg")
        assert not (pathlib.Path(tmp) / "evidence/r/x.jpg").exists()


def test_s3_roundtrip():
    f = FakeS3(); b = S3Backend(client=f, bucket="bkt")
    b.upload(b"data", "k.jpg")
    assert f.storage[("bkt", "k.jpg")] == b"data"
    assert "exp=120" in b.signed_url("k.jpg", expires_in=120)
    b.delete("k.jpg")
    assert ("bkt", "k.jpg") not in f.storage


def test_local_delete_missing():
    with tempfile.TemporaryDirectory() as tmp:
        LocalBackend(pathlib.Path(tmp)).delete("nope.jpg")