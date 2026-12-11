import json
import os
import re
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from time import perf_counter


class _InterProcessFileLock:
    def __init__(self, lock_path: str):
        self.lock_path = lock_path
        self._file_handle = None

    def acquire(self) -> None:
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        self._file_handle = open(self.lock_path, "a+", encoding="utf-8")
        if os.name == "nt":
            import msvcrt

            self._file_handle.seek(0)
            if os.path.getsize(self.lock_path) == 0:
                self._file_handle.write("0")
                self._file_handle.flush()
                self._file_handle.seek(0)
            msvcrt.locking(self._file_handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(self._file_handle.fileno(), fcntl.LOCK_EX)

    def release(self) -> None:
        if not self._file_handle:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._file_handle.seek(0)
                msvcrt.locking(self._file_handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file_handle.fileno(), fcntl.LOCK_UN)
        finally:
            self._file_handle.close()
            self._file_handle = None


class CbseRunLogger:
    MAX_RUNS_PER_FILE = 8

    def __init__(self):
        self._base_dir = os.path.join(
            os.path.dirname(__file__),
            "cbse_logs",
        )
        self._mutex = threading.Lock()
        self._file_lock = _InterProcessFileLock(os.path.join(self._base_dir, ".cbse_log.lock"))
        self._input_cost_per_token = float(os.getenv("CBSE_LOG_INPUT_COST_PER_TOKEN", "0"))
        self._output_cost_per_token = float(os.getenv("CBSE_LOG_OUTPUT_COST_PER_TOKEN", "0"))
        self._fallback_cost_per_token = float(os.getenv("CBSE_LOG_COST_PER_TOKEN", "0"))
        os.makedirs(self._base_dir, exist_ok=True)
        self._errors_path = os.path.join(self._base_dir, "cbse_log_errors.jsonl")

    def _write_error_debug(self, payload: dict) -> None:
        """
        Best-effort error sink for logging failures.
        Never raises (API must not break).
        """
        try:
            payload = dict(payload)
            payload.setdefault("timestamp", self.now_iso())
            with open(self._errors_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=True) + "\n")
        except Exception:
            pass

    def new_run_id(self) -> str:
        return f"run_{uuid.uuid4().hex}"

    def new_timer(self) -> float:
        return perf_counter()

    @staticmethod
    def now_iso() -> str:
        return datetime.now().isoformat()

    def _calculate_cost(self, prompt_tokens: int, output_tokens: int, total_tokens: int) -> float:
        if self._input_cost_per_token or self._output_cost_per_token:
            return round(
                (prompt_tokens * self._input_cost_per_token)
                + (output_tokens * self._output_cost_per_token),
                8,
            )
        return round(total_tokens * self._fallback_cost_per_token, 8)

    @contextmanager
    def _global_lock(self):
        self._mutex.acquire()
        try:
            self._file_lock.acquire()
            try:
                yield
            finally:
                self._file_lock.release()
        finally:
            self._mutex.release()

    def _read_jsonl_entries(self, file_path: str):
        entries = []
        if not os.path.exists(file_path):
            return entries
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except Exception:
                        continue
        except Exception:
            return []
        return entries

    def _append_jsonl_entry(self, file_path: str, entry: dict) -> None:
        with open(file_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=True) + "\n")

    def _current_batch_file(self):
        log_files = [
            f for f in os.listdir(self._base_dir) if re.match(r"^cbse_log_.*_batch\d+\.jsonl$", f)
        ]

        latest_open_file = None
        latest_open_batch = -1
        highest_batch = 0

        for file_name in log_files:
            batch_match = re.search(r"_batch(\d+)\.jsonl$", file_name)
            if not batch_match:
                continue
            batch_no = int(batch_match.group(1))
            highest_batch = max(highest_batch, batch_no)

            file_path = os.path.join(self._base_dir, file_name)
            entries = self._read_jsonl_entries(file_path)
            completed_runs = sum(1 for e in entries if e.get("stage") == "run_end")
            has_summary = any(e.get("stage") == "file_summary" for e in entries)

            if completed_runs < self.MAX_RUNS_PER_FILE and not has_summary and batch_no > latest_open_batch:
                latest_open_batch = batch_no
                latest_open_file = file_path

        if latest_open_file:
            return latest_open_file

        next_batch = highest_batch + 1
        timestamp_part = datetime.now().strftime("%d*%m*%Y*%H*%M")
        file_name = f"cbse_log_{timestamp_part}_batch{next_batch}.jsonl"
        return os.path.join(self._base_dir, file_name)

    def _summarize_file_runs(self, file_path: str):
        entries = self._read_jsonl_entries(file_path)
        run_ends = [e for e in entries if e.get("stage") == "run_end"]
        return {
            "total_runs_in_file": len(run_ends),
            "cumulative_prompt_tokens": sum(int(e.get("total_prompt_tokens", 0) or 0) for e in run_ends),
            "cumulative_output_tokens": sum(int(e.get("total_output_tokens", 0) or 0) for e in run_ends),
            "cumulative_total_tokens": sum(int(e.get("total_tokens", 0) or 0) for e in run_ends),
            "cumulative_total_cost": round(sum(float(e.get("total_cost", 0) or 0) for e in run_ends), 8),
            "has_summary": any(e.get("stage") == "file_summary" for e in entries),
        }

    def log_run_start(
        self,
        run_id: str,
        subject_name,
        chapter_name,
        topic_name,
        number_of_questions,
        start_timestamp: str,
    ) -> None:
        try:
            entry = {
                "stage": "run_start",
                "run_id": run_id,
                "subject_name": subject_name,
                "chapter_name": chapter_name,
                "topic_name": topic_name,
                "number_of_questions": number_of_questions,
                "start_timestamp": start_timestamp,
            }
            with self._global_lock():
                file_path = self._current_batch_file()
                self._append_jsonl_entry(file_path, entry)
        except Exception:
            self._write_error_debug(
                {
                    "stage": "log_run_start_error",
                    "run_id": run_id,
                    "subject_name": subject_name,
                    "chapter_name": chapter_name,
                    "topic_name": topic_name,
                    "number_of_questions": number_of_questions,
                }
            )

    def log_api_call(self, run_id: str, prompt_tokens: int, output_tokens: int, total_tokens: int) -> None:
        try:
            cost = self._calculate_cost(prompt_tokens, output_tokens, total_tokens)
            entry = {
                "stage": "api_call",
                "run_id": run_id,
                "prompt_tokens": int(prompt_tokens),
                "output_tokens": int(output_tokens),
                "total_tokens": int(total_tokens),
                "cost": cost,
                "timestamp": self.now_iso(),
            }
            with self._global_lock():
                file_path = self._current_batch_file()
                self._append_jsonl_entry(file_path, entry)
        except Exception:
            self._write_error_debug(
                {
                    "stage": "log_api_call_error",
                    "run_id": run_id,
                    "prompt_tokens": prompt_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": total_tokens,
                }
            )

    def log_run_end(
        self,
        run_id: str,
        total_prompt_tokens: int,
        total_output_tokens: int,
        total_tokens: int,
        start_timer: float,
    ) -> None:
        try:
            total_cost = self._calculate_cost(total_prompt_tokens, total_output_tokens, total_tokens)
            run_end_entry = {
                "stage": "run_end",
                "run_id": run_id,
                "end_timestamp": self.now_iso(),
                "total_prompt_tokens": int(total_prompt_tokens),
                "total_output_tokens": int(total_output_tokens),
                "total_tokens": int(total_tokens),
                "total_cost": total_cost,
                "total_time_taken": round(perf_counter() - start_timer, 4),
            }
            with self._global_lock():
                file_path = self._current_batch_file()
                self._append_jsonl_entry(file_path, run_end_entry)

                file_totals = self._summarize_file_runs(file_path)
                if (
                    file_totals["total_runs_in_file"] == self.MAX_RUNS_PER_FILE
                    and not file_totals["has_summary"]
                ):
                    self._append_jsonl_entry(
                        file_path,
                        {
                            "stage": "file_summary",
                            "total_runs": self.MAX_RUNS_PER_FILE,
                            "total_prompt_tokens": file_totals["cumulative_prompt_tokens"],
                            "total_output_tokens": file_totals["cumulative_output_tokens"],
                            "total_tokens": file_totals["cumulative_total_tokens"],
                            "total_cost": file_totals["cumulative_total_cost"],
                        },
                    )
        except Exception:
            self._write_error_debug(
                {
                    "stage": "log_run_end_error",
                    "run_id": run_id,
                    "total_prompt_tokens": total_prompt_tokens,
                    "total_output_tokens": total_output_tokens,
                    "total_tokens": total_tokens,
                    "total_time_taken": round(perf_counter() - start_timer, 4),
                }
            )


cbse_run_logger = CbseRunLogger()
