"""
SecureExam-LAN Unified Protocol & Server Implementation
Implements:
- 8-byte binary framing: 'EX' (2B) + MsgType (1B) + Flags (1B) + PayloadLength (4B BE)
- Flags: 0x00 = CLEARTEXT (JSON), 0x01 = AES-128-GCM ENCRYPTED
- Supports complete student exam lifecycle:
  HELLO (0x01) -> AUTH (0x02) -> PAPER (0x03) -> PAPER_ACK (0x04) -> KEY_RELEASE (0x06) -> READY (0x05)
- Submission & Querying:
  SUBMIT (0x07) -> SUBMIT_ACK (0x08)
  SUBMISSION_STATUS_REQ (0x09) -> SUBMISSION_STATUS_RESP (0x0A)
- Enforces strict one-submission rule per student per exam backed by SubmissionDB (SQLite)
- Validates file format (PDF, DOCX, ZIP), file size limits, integrity SHA-256
"""
from __future__ import annotations

import os
import sys
import json
import socket
import ssl
import select
import struct
import hashlib
import threading
import datetime
import uuid
import base64
import ipaddress
import re
from dataclasses import dataclass
from typing import Callable, Optional, Dict, Any, List, Tuple, Set, Union
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Import database module
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from common.database import SubmissionDB, DEFAULT_DB_PATH
from common.submission_files import student_submission_folder
from exam_security import make_password_verifier, verify_password

MAGIC = b"EX"
HEADER = struct.Struct("!2sBBI")
MAX_PAYLOAD = 36 * 1024 * 1024  # accommodates base64 JSON for the 25 MiB upload limit
MAX_UPLOAD_SIZE = 25 * 1024 * 1024  # 25 MB max answer sheet
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".zip"}

CLEARTEXT = 0x00
ENCRYPTED = 0x01

# Protocol Message Types
HELLO = 0x01
AUTH = 0x02
PAPER = 0x03
PAPER_ACK = 0x04
READY = 0x05
KEY_RELEASE = 0x06
SUBMIT = 0x07
SUBMIT_ACK = 0x08
SUBMISSION_STATUS_REQ = 0x09
SUBMISSION_STATUS_RESP = 0x0A

MSG_NAMES = {
    HELLO: "HELLO",
    AUTH: "AUTH",
    PAPER: "PAPER",
    PAPER_ACK: "PAPER_ACK",
    READY: "READY",
    KEY_RELEASE: "KEY_RELEASE",
    SUBMIT: "SUBMIT",
    SUBMIT_ACK: "SUBMIT_ACK",
    SUBMISSION_STATUS_REQ: "SUBMISSION_STATUS_REQ",
    SUBMISSION_STATUS_RESP: "SUBMISSION_STATUS_RESP",
}


class ProtocolError(Exception):
    pass


@dataclass
class Frame:
    msg_type: int
    flags: int
    payload: bytes


def encode_frame(msg_type: int, payload: bytes = b"", flags: int = CLEARTEXT) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ProtocolError("Frame payload exceeds the configured limit")
    return HEADER.pack(MAGIC, msg_type, flags, len(payload)) + payload


def recv_exact(sock: socket.socket, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        chunk = sock.recv(count - len(chunks))
        if not chunk:
            raise ConnectionError("Peer closed the connection")
        chunks.extend(chunk)
    return bytes(chunks)


def recv_frame(sock: socket.socket) -> Frame:
    raw = recv_exact(sock, HEADER.size)
    magic, msg_type, flags, size = HEADER.unpack(raw)
    if magic != MAGIC:
        raise ProtocolError(f"Invalid protocol magic: {magic}; expected EX")
    if size > MAX_PAYLOAD:
        raise ProtocolError(f"Peer announced an oversized payload: {size} bytes")
    return Frame(msg_type, flags, recv_exact(sock, size))


def send_frame(sock: socket.socket, msg_type: int, payload: bytes = b"", flags: int = CLEARTEXT) -> None:
    sock.sendall(encode_frame(msg_type, payload, flags))


def json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class SecureExamServer:
    """
    Production-grade threaded teacher-side server implementing:
    - AES-128-GCM paper distribution compatible with both C++ and Python student clients
    - One-submission rule enforcement backed by SubmissionDB
    - Secure storage in teacher-data/submissions
    """
    def __init__(self, host: str = "0.0.0.0", port: int = 8085,
                 data_dir: Optional[str] = None,
                 log: Callable[[str], None] = print,
                 allowed_ips: Optional[List[str]] = None,
                 allow_all_ips: bool = True,
                 tls_context: Optional[ssl.SSLContext] = None):
        self.host = host
        self._tls_context = tls_context
        self.port = port
        if data_dir is None:
            data_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "teacher-data"))
        self.data_dir = os.path.abspath(data_dir)
        self.submissions_dir = os.path.join(self.data_dir, "submissions")
        os.makedirs(self.submissions_dir, exist_ok=True)
        
        self.db = SubmissionDB(os.path.join(self.data_dir, "secureexam.db"))
        self.log = log

        self.allow_all_ips: bool = allow_all_ips
        self.allowed_networks: List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]] = []
        self._set_allowed_ips_internal(allowed_ips or [], allow_all_ips)
        
        self._stop = threading.Event()
        self._listener: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._sockets = {}
        self._roster_lock = threading.Lock()
        self._lock = threading.Lock()
        self._active_sessions = set()
        self._pending_key_releases: Dict[str, Dict[str, Any]] = {}
        self._submission_lock = threading.Lock()

    def set_ip_access_control(self, allowed_ips: List[str], allow_all_ips: bool):
        """Update IP access control dynamically and safely."""
        with self._lock:
            self._set_allowed_ips_internal(allowed_ips, allow_all_ips)
            denied = [client for client, ip in self._sockets.items() if not self.is_ip_allowed(ip)]
            for client in denied:
                self._close_client(client)
            for pending in self._pending_key_releases.values():
                if not self.is_ip_allowed(pending["ip_address"]):
                    pending["event"].set()
        if denied:
            self.log(f"[Server] Disconnected {len(denied)} client(s) after an IP rule change.")
        mode = "Allow all IPs" if allow_all_ips else f"Allow only: {allowed_ips}"
        self.log(f"[Server] IP access control updated: {mode}")

    def _set_allowed_ips_internal(self, allowed_ips: List[str], allow_all_ips: bool):
        self.allow_all_ips = allow_all_ips
        networks = []
        for item in allowed_ips:
            item = item.strip()
            if not item:
                continue
            try:
                # strict=False allows host bits set in CIDRs, e.g. 192.168.1.10/24 -> 192.168.1.0/24
                # If single IP without slash, ip_network with strict=False treats it as /32 or /128
                net = ipaddress.IPv4Network(item, strict=False)
                networks.append(net)
            except ValueError as e:
                self.log(f"[Server] Warning: Invalid IP/CIDR in allowlist '{item}': {e}")
        self.allowed_networks = networks

    def is_ip_allowed(self, ip_str: str) -> bool:
        """Checks if a given peer IP address is permitted to connect."""
        if self.allow_all_ips:
            return True
        try:
            peer_ip = ipaddress.IPv4Address(ip_str.strip())
            return any(peer_ip in net for net in self.allowed_networks)
        except ValueError:
            return False

    def list_pending_key_releases(self) -> List[Dict[str, str]]:
        """Return authenticated students whose encrypted paper awaits teacher approval."""
        with self._lock:
            return [
                {
                    "student_id": student_id,
                    "ip_address": pending["ip_address"],
                    "exam_id": pending["exam_id"],
                    "exam_name": pending["exam_name"],
                    "connected_since": pending["connected_since"],
                }
                for student_id, pending in self._pending_key_releases.items()
            ]

    def release_paper_key(self, student_id: str, ip_address: str) -> bool:
        """Approve key release only for the currently authenticated student/IP session."""
        with self._lock:
            pending = self._pending_key_releases.get(student_id)
            if not pending or pending["ip_address"] != ip_address or pending["released"] or not self.is_ip_allowed(ip_address):
                return False
            pending["released"] = True
            pending["event"].set()
        self.db.log_event("KEY_RELEASE_APPROVED", student_id, ip_address, "Teacher released the encrypted paper key")
        self.log(f"[Teacher] Key release approved for {student_id} at registered session IP {ip_address}")
        return True

    def _verify_student(self, student_id, password):
        path = os.path.join(self.data_dir, "students.json")
        try:
            with open(path, encoding="utf-8") as source:
                accounts = json.load(source)
            account = next((entry for entry in accounts if entry["student_id"] == student_id), None)
            if not account or not verify_password(password, account):
                return False
        except (OSError, ValueError, TypeError, KeyError):
            return False

        if "password_verifier" not in account:
            try:
                with self._roster_lock:
                    # Concurrent logins may already have upgraded another account.
                    with open(path, encoding="utf-8") as source:
                        accounts = json.load(source)
                    current = next((entry for entry in accounts if entry["student_id"] == student_id), None)
                    if not current or not verify_password(password, current):
                        return False
                    if "password_verifier" not in current:
                        current["password_verifier"] = make_password_verifier(password)
                        current.pop("password_sha256", None)
                        temp_path = path + ".tls-upgrade"
                        with open(temp_path, "w", encoding="utf-8") as target:
                            json.dump(accounts, target, indent=2)
                        os.replace(temp_path, path)
            except (OSError, ValueError, TypeError, KeyError):
                self.log("[Server] Could not upgrade a legacy password. Check the roster file permissions.")
                return False
        return True

    def _get_student_paper(self, student_id: str) -> Tuple[Optional[bytes], str, str]:
        """
        Retrieves paper PDF bytes, exam_id, and exam_name for a given student.
        """
        papers_dir = os.path.join(self.data_dir, "papers")
        json_path = os.path.join(papers_dir, f"{student_id}.json")
        pdf_path = os.path.join(papers_dir, f"{student_id}.pdf")
        
        exam_id = "EXAM_MAIN"
        exam_name = "SecureExam Final Examination"
        course_code = "BCSE308L"
        exam_date = ""

        if os.path.exists(json_path):
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                    cfg = meta.get("exam_config", {})
                    exam_name = cfg.get("course_name", exam_name)
                    course_code = cfg.get("course_code", course_code)
                    exam_date = cfg.get("exam_date", "")
                    exam_id = meta.get("exam_id") or f"{course_code}_{cfg.get('session', 'MAIN')}".replace(" ", "_")
            except Exception:
                pass

        self.db.register_exam(exam_id, exam_name, course_code, exam_date)

        if os.path.exists(pdf_path):
            try:
                with open(pdf_path, "rb") as f:
                    return f.read(), exam_id, exam_name
            except Exception as e:
                self.log(f"[Server] Could not read PDF for {student_id}: {e}")
                return None, exam_id, exam_name
        return None, exam_id, exam_name

    def start(self):
        if self._tls_context is None:
            raise ValueError("A TLS server certificate is required.")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.host, self.port))
            listener.listen(64)
            listener.settimeout(0.5)
        except OSError:
            listener.close()
            raise
        self.port = listener.getsockname()[1]
        self._listener = listener
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        self.log(f"[Server] SecureExam-LAN listening with TLS on port {self.port}.")

    @staticmethod
    def _close_client(client):
        try:
            client.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        client.close()

    def stop(self):
        self._stop.set()
        if self._listener:
            self._listener.close()
        with self._lock:
            for pending in self._pending_key_releases.values():
                pending["event"].set()
            for client in self._sockets:
                self._close_client(client)
        self.log("[Server] Server stopped. All sessions terminated.")

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                raw, address = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            ip = address[0]
            with self._lock:
                denied = self._stop.is_set() or not self.is_ip_allowed(ip)
                if not denied:
                    try:
                        client = self._tls_context.wrap_socket(raw, server_side=True, do_handshake_on_connect=False)
                    except (OSError, ValueError):
                        raw.close()
                        continue
                    self._sockets[client] = ip
            if denied:
                raw.close()
                if not self._stop.is_set():
                    self.log(f"[Server] Rejected connection from {ip} under the IP access rules.")
                continue
            threading.Thread(target=self._handle_client, args=(client, address), daemon=True).start()

    def _handle_client(self, client: socket.socket, address):
        state = "CONNECTED"
        student_id: Optional[str] = None
        current_exam_id = "EXAM_MAIN"
        current_exam_name = "SecureExam Final Examination"
        buffered_paper_hash = ""
        paper_key: Optional[bytes] = None
        pending_key: Optional[Dict[str, Any]] = None

        client_ip = address[0]
        self.log(f"[{address}]: Connected; state={state}")

        try:
            client.settimeout(10)
            client.do_handshake()
            while not self._stop.is_set():
                frame = recv_frame(client)
                kind = frame.msg_type

                # 1. HELLO HANDSHAKE
                if kind == HELLO and state == "CONNECTED":
                    send_frame(client, HELLO, json_bytes({"protocol": "SecureExam-LAN", "version": 2}))
                    continue

                # 2. AUTHENTICATION
                if kind == AUTH and state == "CONNECTED":
                    auth_data = json.loads(frame.payload.decode("utf-8"))
                    cand_id = auth_data.get("student_id", "") if isinstance(auth_data, dict) else ""
                    if not isinstance(cand_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", cand_id) or not self._verify_student(cand_id, auth_data.get("password")):
                        self.log(f"[{address}]: Invalid credentials for student '{cand_id}'")
                        self.db.log_event("AUTH_FAILED", cand_id, client_ip, "Invalid credentials")
                        send_frame(client, AUTH, json_bytes({"accepted": False, "message": "Invalid student ID or password"}))
                        break

                    with self._lock:
                        if cand_id in self._active_sessions:
                            self.log(f"[{address}]: Student '{cand_id}' is already logged in on an active session")
                            self.db.log_event("AUTH_DUPLICATE_SESSION", cand_id, client_ip, "Already logged in")
                            send_frame(client, AUTH, json_bytes({"accepted": False, "message": "This student is already logged in elsewhere"}))
                            break
                        self._active_sessions.add(cand_id)

                    student_id = cand_id
                    client.settimeout(4 * 60 * 60)
                    state = "AUTHENTICATED"
                    self.db.register_student(student_id, client_ip)
                    self.db.log_event("AUTH_SUCCESS", student_id, client_ip, "Student authenticated")
                    self.log(f"[{address}]: Authenticated student: {student_id}")

                    # Read assigned paper
                    pdf_bytes, current_exam_id, current_exam_name = self._get_student_paper(student_id)
                    if not pdf_bytes:
                        self.log(f"[{address}]: No paper assigned for {student_id}")
                        send_frame(client, AUTH, json_bytes({"accepted": False, "message": "No paper assigned for this student"}))
                        break

                    # Check prior submission
                    prior_sub = self.db.get_submission(student_id, current_exam_id)
                    auth_resp = {
                        "accepted": True,
                        "message": "Login accepted",
                        "exam_id": current_exam_id,
                        "exam_name": current_exam_name,
                        "has_submitted": (prior_sub is not None),
                        "submission": prior_sub,
                    }
                    send_frame(client, AUTH, json_bytes(auth_resp))

                    # Encrypt paper with per-session AES-128-GCM key
                    paper_key = os.urandom(16)
                    iv = os.urandom(12)
                    aesgcm = AESGCM(paper_key)
                    # aesgcm.encrypt returns ciphertext + 16-byte tag appended
                    ct_and_tag = aesgcm.encrypt(iv, pdf_bytes, None)
                    tag = ct_and_tag[-16:]
                    ciphertext = ct_and_tag[:-16]

                    # Payload format: IV (12B) || tag (16B) || ciphertext
                    encrypted_payload = iv + tag + ciphertext
                    buffered_paper_hash = hashlib.sha256(encrypted_payload).hexdigest()

                    send_frame(client, PAPER, encrypted_payload, flags=ENCRYPTED)
                    state = "PAPER_BUFFERED"
                    continue

                # 3. PAPER INTEGRITY ACKNOWLEDGEMENT
                if kind == PAPER_ACK and state == "PAPER_BUFFERED":
                    ack = json.loads(frame.payload.decode("utf-8"))
                    ack_student = ack.get("student_id", "")
                    ack_hash = ack.get("paper_hash") or ack.get("sha256")
                    if ack_student != student_id or ack_hash != buffered_paper_hash:
                        self.log(f"[{address}]: PAPER_ACK integrity verification mismatch for {student_id}")
                        break

                    self.log(f"[{address}]: Paper buffered and SHA-256 hash verified for: {student_id}")
                    pending_key = {
                        "event": threading.Event(),
                        "released": False,
                        "ip_address": client_ip,
                        "exam_id": current_exam_id,
                        "exam_name": current_exam_name,
                        "connected_since": datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
                    }
                    with self._lock:
                        if client.fileno() == -1 or not self.is_ip_allowed(client_ip):
                            break
                        self._pending_key_releases[student_id] = pending_key
                    state = "KEY_PENDING"
                    self.log(f"[{address}]: Encrypted paper verified for {student_id}; waiting for teacher key release")

                    client.settimeout(1)
                    while not self._stop.is_set() and not pending_key["event"].wait(timeout=0.25):
                        if client.pending() or select.select([client], [], [], 0)[0]:
                            # The client should send nothing while waiting for its key.
                            client.recv(1)
                            break
                    client.settimeout(4 * 60 * 60)

                    with self._lock:
                        if self._pending_key_releases.get(student_id) is pending_key:
                            del self._pending_key_releases[student_id]

                    if self._stop.is_set() or not pending_key["released"]:
                        self.log(f"[{address}]: Key release cancelled; ending pending session for {student_id}")
                        break

                    state = "READY"
                    key_hex = paper_key.hex()
                    send_frame(client, KEY_RELEASE, json_bytes({"hex_key": key_hex}))
                    send_frame(client, READY, json_bytes({"accepted": True, "message": "READY", "state": "READY"}))
                    continue

                # 4. SUBMISSION STATUS INQUIRY
                if kind == SUBMISSION_STATUS_REQ and state == "READY":
                    req = json.loads(frame.payload.decode("utf-8"))
                    req_exam = req.get("exam_id") or current_exam_id
                    sub = self.db.get_submission(student_id, req_exam)
                    resp = {
                        "student_id": student_id,
                        "exam_id": req_exam,
                        "exam_name": (sub or {}).get("exam_name") or current_exam_name,
                        "has_submitted": (sub is not None),
                        "submission": sub,
                    }
                    send_frame(client, SUBMISSION_STATUS_RESP, json_bytes(resp))
                    continue

                # 5. ANSWER SHEET SUBMISSION
                if kind == SUBMIT:
                    if not student_id:
                        raise ProtocolError("Unauthenticated submission attempt")

                    # Acquire lock to prevent race conditions from concurrent sockets
                    with self._submission_lock:
                        sub_data = json.loads(frame.payload.decode("utf-8"))
                        req_student_id = sub_data.get("student_id", "").strip()
                        req_exam_id = sub_data.get("exam_id", current_exam_id).strip()
                        orig_filename = sub_data.get("filename", "answersheet.pdf").strip()
                        file_b64 = sub_data.get("file_bytes_base64", "")

                        # Basic identity authorization check
                        if req_student_id != student_id:
                            self.db.log_event("UNAUTHORIZED_SUBMIT", student_id, client_ip, f"Mismatched student_id: {req_student_id}")
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": "Student identity mismatch."
                            }))
                            continue

                        # Check if already submitted in DB
                        existing_sub = self.db.get_submission(student_id, req_exam_id)
                        if existing_sub:
                            self.db.log_event("DUPLICATE_SUBMIT_REJECTED", student_id, client_ip, f"Already submitted {existing_sub['submission_id']}")
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": f"Submission rejected: You have already submitted for exam {req_exam_id}.",
                                "submission": existing_sub
                            }))
                            continue

                        # Decode and validate file content
                        try:
                            file_content = base64.b64decode(file_b64)
                        except Exception:
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": "Corrupted or invalid base64 file data."
                            }))
                            continue

                        file_size = len(file_content)
                        if file_size == 0:
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": "Cannot submit empty file."
                            }))
                            continue

                        if file_size > MAX_UPLOAD_SIZE:
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": f"File exceeds maximum allowed size ({MAX_UPLOAD_SIZE // (1024*1024)} MB)."
                            }))
                            continue

                        _, ext = os.path.splitext(orig_filename)
                        ext = ext.lower()
                        if ext not in ALLOWED_EXTENSIONS:
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
                            }))
                            continue

                        # Magic bytes / content validation
                        if ext == ".pdf" and not file_content.startswith(b"%PDF-"):
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": "File claims to be PDF but lacks valid PDF header."
                            }))
                            continue
                        elif ext in {".docx", ".zip"} and not file_content.startswith(b"PK\x03\x04"):
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": f"File claims to be {ext[1:].upper()} but lacks valid ZIP/archive header."
                            }))
                            continue

                        # Compute file hash
                        file_hash = hashlib.sha256(file_content).hexdigest()
                        submission_id = f"SUB-{uuid.uuid4().hex[:12].upper()}"

                        # Sanitize filename and save safely
                        safe_student_id = "".join(c for c in student_id if c.isalnum() or c in "_-")
                        safe_exam_id = "".join(c for c in req_exam_id if c.isalnum() or c in "_-")
                        stored_filename = f"{submission_id}_{safe_student_id}_{safe_exam_id}{ext}"
                        student_folder = student_submission_folder(self.submissions_dir, student_id)
                        storage_path = str(student_folder / stored_filename)

                        # Write file atomically to disk first
                        temp_storage_path = storage_path + ".tmp"
                        try:
                            student_folder.mkdir(parents=True, exist_ok=True)
                            with open(temp_storage_path, "wb") as f_out:
                                f_out.write(file_content)
                            if os.path.exists(storage_path):
                                os.remove(storage_path)
                            os.rename(temp_storage_path, storage_path)
                        except Exception as write_err:
                            if os.path.exists(temp_storage_path):
                                os.remove(temp_storage_path)
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": f"Server storage write failure: {write_err}"
                            }))
                            continue

                        # Atomically commit to database
                        ok, db_msg, record = self.db.record_submission(
                            submission_id=submission_id,
                            student_id=student_id,
                            exam_id=req_exam_id,
                            original_filename=os.path.basename(orig_filename),
                            stored_filename=stored_filename,
                            storage_path=storage_path,
                            file_size=file_size,
                            file_hash=file_hash,
                        )

                        if not ok:
                            # Rollback stored file if database rejected (e.g., race condition)
                            if os.path.exists(storage_path):
                                os.remove(storage_path)
                            self.db.log_event("SUBMIT_FAILED", student_id, client_ip, db_msg)
                            send_frame(client, SUBMIT_ACK, json_bytes({
                                "accepted": False,
                                "message": db_msg,
                                "submission": record
                            }))
                            continue

                        # Success!
                        state = "SUBMITTED"
                        self.log(f"[{address}]: Successfully recorded submission {submission_id} from {student_id} ({file_size} bytes)")
                        self.db.log_event("SUBMIT_SUCCESS", student_id, client_ip, f"Submission {submission_id} saved")
                        
                        send_frame(client, SUBMIT_ACK, json_bytes({
                            "accepted": True,
                            "message": "Answer sheet successfully submitted and recorded.",
                            "submission": record
                        }))
                        continue

                raise ProtocolError(f"Unexpected frame type: 0x{kind:02x} while in state {state}")

        except (ConnectionError, ProtocolError, OSError, ValueError, json.JSONDecodeError) as exc:
            if not self._stop.is_set():
                self.log(f"[{address}]: Session ended ({exc})")
        finally:
            with self._lock:
                self._sockets.pop(client, None)
                if student_id:
                    if pending_key and self._pending_key_releases.get(student_id) is pending_key:
                        del self._pending_key_releases[student_id]
                    self._active_sessions.discard(student_id)
            try:
                client.close()
            except OSError:
                pass
