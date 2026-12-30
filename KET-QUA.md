# KẾT QUẢ — Sửa GĐ1b theo review (job 30022244-hq)

Phạm vi: làm tiếp bản GĐ1b của job `29110646-hq` trong repo `ops/jobs/30022244-hq/repo`, sửa các mục 2–8 của `REVIEW.md`, thêm test cho mục 4–5, chạy lại toàn bộ test publishing, lint/build frontend và Playwright. Không thêm tính năng ngoài phiếu; không sửa mẫu timer thật trên VPS, chỉ sửa mẫu trong báo cáo này.

## Đã làm gì / file nào đổi

### Mang nền GĐ1b vào worktree hiện tại
Repo của job này bắt đầu từ nhánh `task/job-30022244-hq` sạch (main `30ac0dc`), nên các file GĐ1b từ `ops/jobs/29110646-hq/repo` (kể cả file untracked) đã được chép sang trước khi sửa:
- `backend/publishing/coordinator.py`, `management/commands/run_publishing_agent.py`, `migrations/0006_coordinator_assistant.py`, `test_agent_gd1b.py`
- `scripts/run_e2e_gd1b.py`, `src/components/publishing/AssistantPanel.tsx`
- các file GĐ1b đã sửa trong `backend/publishing/{agent,models,prompts,urls,views}.py` và `src/{App.tsx,components/publishing/...}`.

### Sửa theo `REVIEW.md` mục 2–8

| Mục review | Đã sửa gì | File |
|---|---|---|
| **2. Câu lạ không lưu được** | Thêm `looks_like_rule_attempt`: câu có vẻ dặn quy tắc/ghi nhớ nhưng parser chưa nhận ra thì **không chuyển sang AI chat**, trả rõ “Em chưa lưu câu này thành quy tắc…” và hướng dẫn nói theo mẫu. Thêm `reply_claims_remembered`: nếu AI thường vẫn đáp “đã ghi nhớ/đã lưu” thì câu trả lời bị thay bằng thông báo “chưa lưu”. Prompt chat cũng cấm AI nói như đã lưu. | `backend/publishing/coordinator.py`, `backend/publishing/prompts.py` |
| **3. Ra lệnh trong phiếu phải sửa được nháp đã soạn** | Prompt chỉ đạo trong phiếu nay kèm danh sách bản nháp đã soạn (`plan_id`, tiêu đề, kênh, nội dung) và yêu cầu trả `edits: [{plan_id, title, caption, reel_script}]`. Backend áp `edits` vào **đúng `PostPlan`/`PostVariant` đã có** (không tạo nháp mới, không duyệt/đăng). Nếu AI trả caption ở cấp ngoài cùng nhưng câu chỉ đạo là sửa/chỉnh (vd “sửa bài thứ 2 ngắn hơn”) thì áp vào nháp mục tiêu (`bài thứ N`, `#id`, `bài đầu/cuối`, `tất cả`) thay vì tạo nháp mới; chỉ khi yêu cầu “thêm/soạn thêm…” mới tạo nháp mới. Ghi `edited_plan_ids` vào kết quả phiếu. | `backend/publishing/prompts.py`, `backend/publishing/coordinator.py` |
| **4. `event_key` chống trùng không nuốt lần gửi duyệt lại; thông báo không lan theo mô-đun** | `draft_submit` dùng `event_key=publishing_pending_draft_<id>_pending_<lần>` (đếm số thông báo đã gửi của nháp), nội dung cũng ghi “lần gửi duyệt N” để cơ chế chống trùng theo nội dung của `notify_workspace` không nuốt lần sau. Bỏ `target_modules=["social-dashboard"]` ở thông báo nháp chờ duyệt, thông báo hoàn thành phiếu và thông báo lịch định kỳ: chỉ gửi `target_emails` của người nhận (ADMIN vẫn thấy theo quyền sẵn có của `notification_visible_to`). | `backend/publishing/views.py`, `backend/publishing/coordinator.py` |
| **5. Hủy phiếu / worker: cập nhật có điều kiện, không trùng, không kẹt `running`** | - `assistant_job_cancel`: `UPDATE ... WHERE status IN (queued,running)` có điều kiện; 0 dòng thì trả 400, không đè `done/cancelled`.<br>- Worker nhận phiếu bằng `UPDATE ... WHERE status=queued -> running` (claim có điều kiện, không chạy trùng).<br>- Mọi lần ghi tiến độ/trạng thái của worker dùng `_save_job_if_running` (`WHERE status=running`): hủy giữa chừng thì worker dừng, không ghi đè `cancelled`, không gửi chat/thông báo hoàn thành.<br>- `process_pending_jobs` thu hồi phiếu `running` quá `STALE_RUNNING_AFTER = 10 phút` (worker crash) về `queued`, đổi bước đang `running` thành `pending` rồi chạy tiếp.<br>- `add_message_to_job` (gửi chỉ đạo trong phiếu) cũng cập nhật có điều kiện `WHERE status != cancelled`, không đè phiếu vừa hủy.<br>- Nhánh lỗi exception chỉ cập nhật khi trạng thái còn `queued/running`, không đè `cancelled/done`. | `backend/publishing/views.py`, `backend/publishing/coordinator.py` |
| **6. Lỗi 500 không trả `{exc}`** | `assistant_messages` khi exception chỉ `logger.exception(...)` và trả `{"error": "Không xử lý được tin nhắn lúc này, chị thử lại sau."}`; không lộ chi tiết hệ thống. | `backend/publishing/views.py` |
| **7. Mẫu timer trong KET-QUA đối chiếu service thật** | Mục “Cài timer” bên dưới đã sửa theo `workspace-schedule-sync.service` và `workspace-django.service` trong repo (`/var/www/ft-workspace/backend`, User `workspace`, Group `www-data`, `EnvironmentFile=/var/www/ft-workspace/backend/.env`, `Environment=DJANGO_DB_PATH=/home/workspace/ft-workspace-data/workspace.sqlite3`, `ExecStart=/var/www/ft-workspace/.venv/bin/python manage.py ...`), đúng với `deploy.sh` (`VENV_DIR="$PROJECT_DIR/.venv"`). | `KET-QUA.md` |
| **8. Ưu tiên quy tắc chủ kênh vs người soạn; parse bool đúng** | `get_agent_rules` trả nhóm quy tắc **chủ kênh trước**, rồi quy tắc người soạn; trong từng nhóm mới nhất trước, trùng nội dung chỉ giữ bản ưu tiên cao. Prompt soạn nháp ghi rõ thứ tự ưu tiên, mâu thuẫn thì quy tắc chủ kênh thắng. Thêm `_payload_bool`/`_coerce_bool` xử lý `"false"`, `"0"`, `"off"`, `"không"`… thành `False` (không còn `bool("false") == True`), áp cho PATCH quy tắc/lịch, tạo lịch, và các trường bool kênh/plan liên quan (`isShared`, `isActive`, `auto_generate_variants`). | `backend/publishing/agent.py`, `backend/publishing/prompts.py`, `backend/publishing/views.py` |

### Test mới (`backend/publishing/test_agent_gd1b.py`, `ReviewFixTests`)
1. `test_rule_attempt_not_saved_and_ai_claim_guard` — câu lạ “Nhớ kiểm tra lại tên trường giúp em” không lưu, trả “chưa lưu”, không gọi AI; AI trả “đã ghi nhớ” bị thay bằng “chưa lưu”.
2. `test_follow_up_edits_existing_draft_in_place` — chỉ đạo “Sửa bài thứ 2 ngắn hơn nhé” + AI trả `edits` → sửa đúng nháp #2 tại chỗ, số `PostPlan` không tăng, vẫn `draft`, `edited_plan_ids` có #2, prompt có danh sách nháp.
3. `test_follow_up_top_level_caption_with_edit_instruction_edits_target` — cùng câu chỉ đạo nhưng AI trả caption cấp ngoài → vẫn sửa nháp #2, không tạo nháp mới.
4. `test_resubmit_notification_not_swallowed_and_targeted` — gửi duyệt 2 lần tạo 2 thông báo khác `event_key`; `target_modules` rỗng; người khác có mô-đun không thấy, người nhận thấy.
5. `test_cancel_does_not_overwrite_done_and_works_conditionally` — cancel phiếu `done` trả 400 và giữ nguyên; phiếu `queued` hủy được.
6. `test_worker_cancelled_mid_run_is_not_overwritten` — worker chạy giữa chừng bị hủy → trạng thái ở lại `cancelled`, không ghi chat/thông báo hoàn thành.
7. `test_worker_no_duplicate_run_and_recovers_stale_running` — phiếu `running` còn mới không bị worker khác chạy; hai tham chiếu cùng phiếu `queued` chỉ một worker nhận; phiếu `running` quá 10 phút bị thu hồi và chạy tiếp tới `done`.
8. `test_assistant_message_500_hides_exception` — lỗi 500 trả thông báo chung, không chứa chuỗi exception.
9. `test_owner_rules_priority_and_string_false_bool_parsing` — quy tắc chủ kênh đứng trước quy tắc người soạn trong `get_agent_rules` và prompt; `{"isActive": "false"}` (PATCH quy tắc, PATCH/tạo lịch) thành `False`, `"true"` thành `True`.
- Cập nhật test cũ: `test_draft_submit_notifies_workspace_pending_draft` tìm `event_key` theo tiền tố và kiểm `target_modules` rỗng; `test_long_job...` kiểm thông báo phiếu không có `target_modules` và không tới người khác có mô-đun.

### E2E / ảnh
- `scripts/run_e2e_gd1b.py`: đổi `VENV_PY` sang `/tmp/tv/bin/python`; thêm bước 3b gửi chỉ đạo “Sửa bài thứ 2 ngắn hơn nhé” trong phiếu qua giao diện, chạy worker (AI mock), thấy “Đã sửa bản nháp”, chụp `05-sửa-nháp-trong-phiếu-{1440px,390px}.png`.
- Ảnh hiện có 5 mốc trong `docs/tasks/gd1b-screens/` (thư mục này bị `.gitignore` sẵn trong repo nên không đưa vào `result.patch`).

## Đối chiếu tiêu chí “xong” của phiếu

| Tiêu chí | Kết quả | Bằng chứng |
|---|---|---|
| Sửa mục 2–8 của REVIEW.md | **ĐẠT** | Bảng mục 2–8 phía trên + test `ReviewFixTests` (9 test). |
| Toàn bộ test publishing đạt | **ĐẠT** | `cd backend && /tmp/tv/bin/python manage.py test publishing`: **Ran 99 tests — OK** (82 cũ GĐ1 + 8 GĐ1b cũ + 9 mới). |
| Cài Django bằng `/tmp/tv` | **ĐẠT** | `python3 -m venv /tmp/tv && /tmp/tv/bin/pip install -r backend/requirements.txt` thành công, dùng `/tmp/tv/bin/python` chạy test/E2E. |
| Build + lint FE sạch | **ĐẠT** | `npm run lint`: 3 check script OK, `tsc --noEmit` sạch, eslint **0 errors / 854 warnings** (warning có sẵn kiểu `any`, jsx-a11y…); `npm run build`: **✓ built in 1m 1s**. Không sửa frontend trong lần vá này. |
| Ảnh Playwright | **ĐẠT** | `/tmp/tv/bin/python scripts/run_e2e_gd1b.py` chạy xong (`[Done] E2E GĐ1b hoàn tất.`), in `[Worker follow-up] ... "Đã sửa bản nháp #2"`; ảnh 5 mốc trong `docs/tasks/gd1b-screens/` (`01`–`05`, mỗi mốc 1440px + 390px). |
| `git add -N` mọi file mới, không kèm node_modules | **ĐẠT** | Đã chạy `git add -N` 6 file code mới: `backend/publishing/coordinator.py`, `backend/publishing/management/commands/run_publishing_agent.py`, `backend/publishing/migrations/0006_coordinator_assistant.py`, `backend/publishing/test_agent_gd1b.py`, `scripts/run_e2e_gd1b.py`, `src/components/publishing/AssistantPanel.tsx`; `node_modules` (symlink) để untracked, không add. |

## Cài timer (mẫu đã đối chiếu service thật trong repo)

Chưa tạo/cài systemd timer thật (chủ làm sau, đúng phạm vi phiếu). Các giá trị dưới đây đối chiếu trực tiếp với `workspace-schedule-sync.service`, `workspace-schedule-sync.timer`, `workspace-django.service` trong repo và `deploy.sh` (venv ở `/var/www/ft-workspace/.venv`):

```ini
# /etc/systemd/system/workspace-publishing-agent.service
[Unit]
Description=FT Workspace publishing assistant (schedules + background jobs)
After=network-online.target workspace-django.service
Wants=network-online.target

[Service]
Type=oneshot
User=workspace
Group=www-data
WorkingDirectory=/var/www/ft-workspace/backend
EnvironmentFile=/var/www/ft-workspace/backend/.env
Environment=DJANGO_DB_PATH=/home/workspace/ft-workspace-data/workspace.sqlite3
ExecStart=/var/www/ft-workspace/.venv/bin/python manage.py run_publishing_agent

# /etc/systemd/system/workspace-publishing-agent.timer
[Unit]
Description=Run publishing assistant every 2 minutes

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min
RandomizedDelaySec=10
Unit=workspace-publishing-agent.service

[Install]
WantedBy=timers.target
```

- Lệnh `run_publishing_agent` chạy cả lịch định kỳ đến hạn và phiếu nền đang chờ; có `--jobs-only` / `--schedules-only` / `--now ISO` để tách hoặc chạy thử.
- Chủ cài bằng `sudo systemctl daemon-reload && sudo systemctl enable --now workspace-publishing-agent.timer` (không tự chạy).

## Chạy thật vs. giả lập

- **Chạy thật:** backend Django (models/migration, API chat/quy tắc/phiếu/lịch, parser tiếng Việt, luồng tạo `PostPlan`/`PostVariant`/`SocialInboxItem`, notification Workspace, lệnh `run_publishing_agent` trên SQLite tạm của test/E2E); frontend React build thật; Playwright thao tác DOM thật (Chromium headless) + backend thật + tiến trình `manage.py run_publishing_agent --jobs-only` thật.
- **Giả lập:** AI (`execute_ai_command`) được mock trong unit test và E2E (`AI_AGY_COMMAND` trỏ `/tmp/gd1b-e2e/mock_ai.py`). Chưa gọi AI thật; chưa chạy trên production.

## Chỗ chưa chắc / ghi chú

- Nhận diện câu dạy quy tắc/đặt lịch/việc dài vẫn là heuristic tiếng Việt (dấu/không dấu); câu diễn đạt lạ giờ trả “chưa lưu” nếu có dấu hiệu dặn quy tắc, còn lại đi chat AI với ràng buộc không được nói đã lưu. Muốn hiểu linh hoạt hơn cần thêm lớp trích ý định bằng AI (chưa làm).
- Chỉ đạo sửa nháp: ưu tiên `edits` theo `plan_id` do AI trả; nếu AI không trả `edits` mà chỉ trả caption cấp ngoài, backend dùng heuristic câu lệnh (`bài thứ N`, `#id`, đầu/cuối/tất cả) và mặc định sửa nháp đầu tiên nếu không xác định được mục tiêu. Chưa có UI chọn nháp để sửa; người dùng nêu bài hoặc mã nháp trong câu chỉ đạo.
- Worker thu hồi phiếu `running` quá 10 phút coi như worker crash; nếu một bước thật sự chạy lâu hơn 10 phút (vd nhiều kênh × gọi AI chậm) có thể bị worker khác nhặt lại — với bước soạn nháp hiện tại mỗi bước 1 lần gọi AI nên thời gian thường ngắn; có thể chỉnh `STALE_RUNNING_AFTER` nếu chủ muốn.
- Thông báo chỉ gửi `target_emails` nên không lan tới mọi người có mô-đun `social-dashboard`; theo chính sách sẵn có của `notification_visible_to`, tài khoản `ADMIN` vẫn thấy mọi thông báo (không đổi quyền hệ thống).
- Mẫu timer đối chiếu file service/timer mẫu trong repo và `deploy.sh`; chưa đọc `/etc/systemd/system/workspace-schedule-sync.service` trực tiếp trên VPS (theo quy tắc không đụng VPS/cấu hình systemd).
