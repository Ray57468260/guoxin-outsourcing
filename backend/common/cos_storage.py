"""私有 COS 存储；固定凭据只留在服务端，访问链接使用 STS 临时凭据签名。"""
import json
import mimetypes
import re
import threading
import time
from tempfile import SpooledTemporaryFile
from urllib.parse import quote

from django.conf import settings
from django.core.files import File
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


class CosStorageError(OSError):
    pass


class CosFile(File):
    def __init__(self, stream, name, storage):
        super().__init__(stream, name=name)
        self.storage = storage

    def open(self, mode="rb", *args, **kwargs):
        if self.closed:
            self.file = self.storage.open(self.name, mode).file
        else:
            self.seek(0)
        return self


def object_key(name, allow_empty=False):
    name = str(name)
    if not name and allow_empty:
        return ""
    if (not name or name.startswith("/") or "\\" in name or
            any(part in ("", ".", "..") or part != part.rstrip(" .") or
                any(ord(char) < 32 or char in ":*?" for char in part) for part in name.split("/"))):
        raise ValueError("附件对象路径无效。")
    return name


@deconstructible
class CosStorage(Storage):
    def __init__(self):
        self.options = settings.COS_STORAGE
        self._client = None
        self._credentials = {}
        self._lock = threading.Lock()

    def _config(self):
        if not all(self.options.get(key) for key in ("secret_id", "secret_key", "region", "bucket")):
            raise CosStorageError("COS 配置不完整，请检查 linux_env.sh。")
        if not re.fullmatch(r"[a-z0-9-]+-\d+", self.options["bucket"]):
            raise CosStorageError("COS 桶名须包含 APPID。")
        return self.options

    @property
    def client(self):
        if self._client is None:
            with self._lock:
                if self._client is None:
                    from qcloud_cos import CosConfig, CosS3Client
                    options = self._config()
                    self._client = CosS3Client(CosConfig(
                        Region=options["region"], SecretId=options["secret_id"],
                        SecretKey=options["secret_key"], Scheme="https", Timeout=30,
                        PoolConnections=16, PoolMaxSize=16,
                    ))
        return self._client

    def _request(self, method, **kwargs):
        from qcloud_cos import CosServiceError, CosClientError
        try:
            return getattr(self.client, method)(Bucket=self._config()["bucket"], **kwargs)
        except CosServiceError as error:
            if error.get_status_code() == 404:
                raise FileNotFoundError("附件不存在。") from None
            raise CosStorageError("COS 对象操作失败，请检查存储权限或稍后重试。") from None
        except CosClientError:
            raise CosStorageError("COS 连接失败，请稍后重试。") from None

    def stat(self, name):
        return self._request("head_object", Key=object_key(name))

    def exists(self, name):
        try:
            self.stat(name)
            return True
        except FileNotFoundError:
            return False

    def size(self, name):
        return int(self.stat(name)["Content-Length"])

    def get_modified_time(self, name):
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(self.stat(name)["Last-Modified"])

    def put(self, name, content, *, overwrite=False):
        name = object_key(name)
        headers = {"ContentType": mimetypes.guess_type(name)[0] or "application/octet-stream",
                   "CacheControl": "private, max-age=300"}
        extra = {}
        if not overwrite:
            extra["x-cos-forbid-overwrite"] = "true"
        if extra:
            # SDK 的 Metadata 参数也用于透传扩展请求头。
            headers["Metadata"] = extra
        self._request("put_object", Key=name, Body=content, EnableMD5=True, **headers)
        return name

    def _save(self, name, content):
        stream = content.file if isinstance(content, File) and hasattr(content, "file") else content
        stream.seek(0)
        return self.put(name, stream)

    def _open(self, name, mode="rb"):
        if mode not in ("r", "rb"):
            raise ValueError("请通过 save 或 put 写入 COS 对象。")
        response = self._request("get_object", Key=object_key(name))
        stream = response["Body"].get_raw_stream()
        local = SpooledTemporaryFile(max_size=3 * 1024 * 1024)
        try:
            while chunk := stream.read(1024 * 1024):
                local.write(chunk)
            local.seek(0)
        except Exception:
            local.close()
            raise CosStorageError("COS 附件读取失败，请稍后重试。") from None
        finally:
            stream.close()
        return CosFile(local, name, self)

    def delete(self, name):
        if name:
            try:
                self._request("delete_object", Key=object_key(name))
            except FileNotFoundError:
                pass

    def list_objects(self, prefix="", marker="", limit=1000):
        prefix = object_key(prefix.rstrip("/"), allow_empty=True) + ("/" if prefix.endswith("/") else "")
        return self._request("list_objects", Prefix=prefix, Marker=marker, MaxKeys=min(max(int(limit), 1), 1000))

    def listdir(self, path):
        prefix = object_key(path.rstrip("/"), allow_empty=True)
        prefix = prefix + "/" if prefix else ""
        folders, files, marker = set(), [], ""
        while True:
            page = self.list_objects(prefix, marker)
            for item in page.get("Contents", []):
                tail = item["Key"][len(prefix):]
                if "/" in tail:
                    folders.add(tail.split("/", 1)[0])
                elif tail:
                    files.append(tail)
            if str(page.get("IsTruncated", "false")).lower() != "true":
                return sorted(folders), files
            marker = page["NextMarker"]

    def url(self, name):
        # 保留稳定入口，先经过登录和模块权限，再签发临时 COS 链接。
        return settings.MEDIA_URL + quote(object_key(name), safe="/")

    def _read_credentials(self, name):
        from tencentcloud.common import credential
        from tencentcloud.common.profile.client_profile import ClientProfile
        from tencentcloud.common.profile.http_profile import HttpProfile
        from tencentcloud.sts.v20180813 import models, sts_client
        from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
        options = self._config()
        # 只允许读取当前委外材料附件目录；临时 SecretKey 不下发给浏览器。
        parts = name.split("/")
        scope = "/".join(parts[:2]) + "/" if len(parts) > 2 and parts[0] == "outsourcing" else name
        with self._lock:
            cached = self._credentials.get(scope)
            if cached and cached["expires"] > time.time() + 360:
                return cached
            appid = options["bucket"].rsplit("-", 1)[1]
            resource = f"qcs::cos:{options['region']}:uid/{appid}:{options['bucket']}/{scope}"
            if scope.endswith("/"):
                resource += "*"
            request = models.GetFederationTokenRequest()
            request.Name = "guoxinMediaRead"
            request.DurationSeconds = 1800
            request.Policy = json.dumps({"version": "2.0", "statement": [{"effect": "allow",
                "action": ["name/cos:GetObject"], "resource": [resource]}]})
            profile = ClientProfile(httpProfile=HttpProfile(reqTimeout=15))
            try:
                client = sts_client.StsClient(credential.Credential(options["secret_id"], options["secret_key"]),
                                             options["region"], profile)
                result = client.GetFederationToken(request)
            except TencentCloudSDKException:
                raise CosStorageError("COS 临时授权失败，请检查 STS 权限或稍后重试。") from None
            cached = {"id": result.Credentials.TmpSecretId, "key": result.Credentials.TmpSecretKey,
                      "token": result.Credentials.Token, "expires": result.ExpiredTime}
            self._credentials = {key: value for key, value in self._credentials.items() if value["expires"] > time.time() + 360}
            self._credentials[scope] = cached
            return cached

    def temporary_url(self, name, *, filename="", as_attachment=False):
        from qcloud_cos import CosConfig, CosS3Client
        name = object_key(name)
        options = self._config()
        token = self._read_credentials(name)
        seconds = min(int(options.get("url_ttl", 300)), int(token["expires"] - time.time()) - 30)
        if seconds < 1:
            raise CosStorageError("COS 临时授权已过期，请重试。")
        params = {"x-cos-security-token": token["token"]}
        if filename or as_attachment:
            disposition = "attachment" if as_attachment else "inline"
            params["response-content-disposition"] = f"{disposition}; filename*=UTF-8''{quote(filename or name.rsplit('/', 1)[-1], safe='')}"
        client = CosS3Client(CosConfig(Region=options["region"], SecretId=token["id"], SecretKey=token["key"],
                            Token=token["token"], Scheme="https", Timeout=30, Domain=options.get("domain") or None))
        url = client.get_presigned_url(Bucket=options["bucket"], Key=name, Method="GET", Expired=seconds, Params=params)
        return url
