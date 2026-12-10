import React, { useEffect, useMemo, useState } from 'react';
import { Bot, Edit3, Eye, EyeOff, KeyRound, Lock, Plus, Search, Settings2, Shield, Trash2, Unlock, Users, Wand2, X } from 'lucide-react';
import PasswordStrengthHints, { generateStrongPassword } from '../ui/PasswordStrengthHints';
import { UserProfile, UserRole } from '../../types';
import ConfirmModal from '../ConfirmModal';
import { appDialog } from '../AppDialog';
import Field from '../ui/FormField';
import ModalDialog, { type ModalDialogProps } from '../ui/ModalDialog';
import { bearerHeaders } from '../../lib/format';

interface AccountManagementProps { idToken: string; userRole: UserRole; }
type EmploymentStatus = 'ACTIVE' | 'SUSPENDED' | 'TERMINATED' | 'PENDING';
type CatalogueItem = { id: number; name: string; code?: string; isActive: boolean };
type EmployeeDraft = { name: string; employeeCode: string; email: string; phone: string; departmentIds: string[]; jobTitleId: string; managerEmail: string; startDate: string; role: UserRole; employmentStatus: EmploymentStatus; accessModules: string[]; password: string };
type DirectoryAccount = Omit<UserProfile, 'role'> & { role: UserRole | 'BOT' };
type AccountDirectory = 'employee' | 'bot';

const roleLabels: Record<UserRole, string> = { ADMIN: 'Quản trị viên', MANAGER: 'Quản lý', EMPLOYEE: 'Nhân viên', VIEWER: 'Chỉ xem' };
const statusLabels: Record<EmploymentStatus, string> = { ACTIVE: 'Đang hoạt động', SUSPENDED: 'Tạm khóa', TERMINATED: 'Đã nghỉ việc', PENDING: 'Chưa kích hoạt' };
const directoryOptions = [
  { id: 'employee', label: 'Danh sách nhân viên', Icon: Users },
  { id: 'bot', label: 'Bot AI', Icon: Bot },
] as const;
const botStatusLabels: Record<EmploymentStatus, string> = { ...statusLabels, TERMINATED: 'Đã ngừng hoạt động' };
const accountRoleLabel = (role: DirectoryAccount['role']) => role === 'BOT' ? 'Bot AI' : roleLabels[role];
const moduleLabels: Record<string, string> = {
  'work-schedule': 'Lịch làm việc',
  'social-dashboard': 'Truyền thông',
  attendance: 'Công ca',
  'communication-tools': 'Bộ công cụ FermatTech',
  examination: 'Khảo thí',
  'digital-training': 'Đào tạo số',
  'finance-report': 'Báo cáo thu chi',
};
const communicationModules = ['email-builder', 'signature-builder', 'qr-generator'];
const defaultAccessModules = ['work-schedule', 'attendance', 'email-builder', 'signature-builder', 'qr-generator'];
const blankDraft = (): EmployeeDraft => ({ name: '', employeeCode: '', email: '', phone: '', departmentIds: [], jobTitleId: '', managerEmail: '', startDate: '', role: 'EMPLOYEE', employmentStatus: 'PENDING', accessModules: defaultAccessModules, password: 'Ft@12345' });
const authHeaders = (token: string) => bearerHeaders(token, true);
const hasDraftModule = (modules: string[], key: string) => key === 'communication-tools'
  ? communicationModules.some(module => modules.includes(module))
  : modules.includes(key);
const toggleDraftModule = (modules: string[], key: string, checked: boolean) => {
  const keys = key === 'communication-tools' ? communicationModules : [key];
  return checked ? Array.from(new Set([...modules, ...keys])) : modules.filter(module => !keys.includes(module));
};

const Dialog = (props: ModalDialogProps) => <ModalDialog wideClassName="max-w-5xl" {...props} />;

export default function AccountManagement({ idToken, userRole }: AccountManagementProps) {
  const [directory, setDirectory] = useState<AccountDirectory>('employee');
  const [employees, setEmployees] = useState<DirectoryAccount[]>([]);
  const [bots, setBots] = useState<DirectoryAccount[]>([]);
  // Người quản lý phải chọn được trong toàn bộ nhân sự, không chỉ trang đang hiển thị của bảng.
  const [staffOptions, setStaffOptions] = useState<{ name: string; email: string }[]>([]);
  const [departments, setDepartments] = useState<CatalogueItem[]>([]);
  const [titles, setTitles] = useState<CatalogueItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [search, setSearch] = useState('');
  const [departmentFilter, setDepartmentFilter] = useState('');
  const [titleFilter, setTitleFilter] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [draft, setDraft] = useState<EmployeeDraft>(blankDraft);
  const [editing, setEditing] = useState<DirectoryAccount | null>(null);
  const [employeeModal, setEmployeeModal] = useState(false);
  const [employeeFormError, setEmployeeFormError] = useState('');
  const [viewing, setViewing] = useState<DirectoryAccount | null>(null);
  const [passwordTarget, setPasswordTarget] = useState<DirectoryAccount | null>(null);
  const [newPassword, setNewPassword] = useState('');
  // Shown inside the reset dialog: the page notice sits behind the modal overlay.
  const [resetPasswordError, setResetPasswordError] = useState('');
  const [showDraftPassword, setShowDraftPassword] = useState(false);
  const [showResetPassword, setShowResetPassword] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<DirectoryAccount | null>(null);
  const [catalogue, setCatalogue] = useState<'department' | 'title' | null>(null);
  const [catalogueName, setCatalogueName] = useState('');
  const [catalogueCode, setCatalogueCode] = useState('');
  const [editingCatalogue, setEditingCatalogue] = useState<CatalogueItem | null>(null);
  const [currentUserEmail, setCurrentUserEmail] = useState('');
  const [listRevision, setListRevision] = useState(0);
  const pageSize = 10;
  const canManage = userRole === 'ADMIN' || userRole === 'MANAGER';
  const isAdmin = userRole === 'ADMIN';
  const isBotDirectory = directory === 'bot';
  const users = isBotDirectory ? bots : employees;

  const currentManager = editing?.manager && editing.manager.email === draft.managerEmail ? editing.manager : null;
  const managerOptions = [
    ...staffOptions.filter(item => item.email !== editing?.email),
    // Giữ người quản lý hiện tại (kể cả đã nghỉ) để lưu hồ sơ không làm mất giá trị.
    ...(currentManager && !staffOptions.some(item => item.email === currentManager.email) ? [currentManager] : []),
  ];

  const query = useMemo(() => new URLSearchParams({
    account_type: directory,
    page: String(page),
    page_size: String(pageSize),
    ...(search ? { search } : {}),
    ...(departmentFilter ? { department: departmentFilter } : {}),
    ...(titleFilter ? { job_title: titleFilter } : {}),
    ...(!isBotDirectory && roleFilter ? { role: roleFilter } : {}),
    ...(statusFilter ? { status: statusFilter } : {}),
  }), [directory, page, search, departmentFilter, titleFilter, isBotDirectory, roleFilter, statusFilter]);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    const listError = isBotDirectory ? 'Không thể tải danh sách bot AI.' : 'Không thể tải danh sách nhân viên.';
    const setAccounts = isBotDirectory ? setBots : setEmployees;
    const load = async () => {
      try {
        const response = await fetch(`/api/auth/users?${query}`, {
          headers: { Authorization: `Bearer ${idToken}` },
          signal: controller.signal,
        });
        const data = await response.json().catch(() => ({}));
        if (controller.signal.aborted) return;
        if (!response.ok) throw new Error(data.error || listError);
        setAccounts(data.results || []);
        setTotal(data.total || 0);
        setDepartments(data.departments || []);
        setTitles(data.jobTitles || []);
        setCurrentUserEmail(data.currentUserEmail || '');
      } catch (error) {
        if (controller.signal.aborted) return;
        setAccounts([]);
        setTotal(0);
        setNotice({ type: 'error', text: error instanceof Error ? error.message : listError });
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    const timer = window.setTimeout(() => void load(), search ? 250 : 0);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query, idToken, isBotDirectory, search, listRevision]);
  const reloadList = () => setListRevision(value => value + 1);
  useEffect(() => { setPage(1); }, [search, departmentFilter, titleFilter, roleFilter, statusFilter]);
  useEffect(() => { if (!employeeModal) return; void fetch('/api/auth/assignable-staff', { headers: { Authorization: `Bearer ${idToken}` } }).then(response => response.ok ? response.json() : []).then(data => setStaffOptions(Array.isArray(data) ? data : [])).catch(() => setStaffOptions([])); }, [employeeModal, idToken]);
  const selectDirectory = (nextDirectory: AccountDirectory) => {
    if (nextDirectory === directory) return;
    setLoading(true);
    setTotal(0);
    setPage(1);
    setSearch('');
    setDepartmentFilter('');
    setTitleFilter('');
    setRoleFilter('');
    setStatusFilter('');
    setDirectory(nextDirectory);
  };
  const showError = (error: any) => setNotice({ type: 'error', text: error.message || 'Có lỗi xảy ra.' });
  const closeEmployeeModal = () => { setEmployeeFormError(''); setEditing(null); setDraft(blankDraft()); setShowDraftPassword(false); setEmployeeModal(false); };
  const openCreate = () => { setEmployeeFormError(''); setEditing(null); setDraft(blankDraft()); setEmployeeModal(true); };
  const openEdit = (user: DirectoryAccount) => { if (user.role === 'BOT') return; setEmployeeFormError(''); setEditing(user); setEmployeeModal(true); setDraft({ name: user.name || '', employeeCode: user.employeeCode || '', email: user.email, phone: user.phone || '', departmentIds: (user.departments?.length ? user.departments : user.department ? [user.department] : []).map(item => String(item.id)), jobTitleId: user.jobTitle ? String(user.jobTitle.id) : '', managerEmail: user.manager?.email || '', startDate: user.startDate || '', role: user.role, employmentStatus: user.employmentStatus || 'ACTIVE', accessModules: user.accessModules || [], password: '' }); };
  const submitEmployee = async (event: React.FormEvent) => { event.preventDefault(); if (!canManage || saving) return; setSaving(true); setEmployeeFormError(''); try { const url = editing ? `/api/auth/users/${encodeURIComponent(editing.email)}` : '/api/auth/users'; const response = await fetch(url, { method: editing ? 'PUT' : 'POST', headers: authHeaders(idToken), body: JSON.stringify(draft) }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || 'Không thể lưu nhân viên.'); const message = data.message || 'Đã lưu nhân viên.'; closeEmployeeModal(); setNotice({ type: 'success', text: message }); reloadList(); } catch (error: any) { const message = error.message || 'Không thể lưu nhân viên.'; setEmployeeFormError(message); setNotice({ type: 'error', text: message }); } finally { setSaving(false); } };
  const openResetPassword = (user: DirectoryAccount) => { setPasswordTarget(user); setNewPassword(''); setResetPasswordError(''); };
  const closeResetPassword = () => { setPasswordTarget(null); setNewPassword(''); setResetPasswordError(''); };
  const resetPassword = async () => { if (!passwordTarget || !newPassword.trim()) return; setSaving(true); setResetPasswordError(''); try { const response = await fetch(`/api/auth/users/${encodeURIComponent(passwordTarget.email)}/reset-password`, { method: 'POST', headers: authHeaders(idToken), body: JSON.stringify({ password: newPassword }) }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || 'Không thể đặt lại mật khẩu.'); setNotice({ type: 'success', text: data.message || 'Đã đặt lại mật khẩu.' }); closeResetPassword(); } catch (error: any) { setResetPasswordError(error?.message || 'Không thể đặt lại mật khẩu.'); } finally { setSaving(false); } };
  const updateStatus = async (user: DirectoryAccount, next: EmploymentStatus) => { try { const response = await fetch(`/api/auth/users/${encodeURIComponent(user.email)}`, { method: 'PATCH', headers: authHeaders(idToken), body: JSON.stringify({ name: user.name || user.email, employeeCode: user.employeeCode || '', phone: user.phone || '', departmentIds: (user.departments?.length ? user.departments : user.department ? [user.department] : []).map(item => String(item.id)), jobTitleId: user.jobTitle?.id || '', managerEmail: user.manager?.email || '', startDate: user.startDate || '', role: user.role, employmentStatus: next, accessModules: user.accessModules || [] }) }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || 'Không thể cập nhật trạng thái.'); setNotice({ type: 'success', text: data.message || 'Đã cập nhật trạng thái.' }); reloadList(); } catch (error: any) { showError(error); } };
  const deleteEmployee = async () => { if (!deleteTarget) return; try { const response = await fetch(`/api/auth/users/${encodeURIComponent(deleteTarget.email)}`, { method: 'DELETE', headers: { Authorization: `Bearer ${idToken}` } }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || 'Không thể xóa nhân viên.'); setNotice({ type: 'success', text: data.message || 'Đã xóa nhân viên.' }); setDeleteTarget(null); reloadList(); } catch (error: any) { showError(error); } };
  const saveCatalogue = async (event: React.FormEvent) => { event.preventDefault(); if (!catalogue) return; const base = catalogue === 'department' ? '/api/auth/departments' : '/api/auth/job-titles'; const url = editingCatalogue ? `${base}/${editingCatalogue.id}` : base; try { const response = await fetch(url, { method: editingCatalogue ? 'PATCH' : 'POST', headers: authHeaders(idToken), body: JSON.stringify({ name: catalogueName, code: catalogueCode, isActive: editingCatalogue?.isActive ?? true }) }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || 'Không thể lưu danh mục.'); setCatalogueName(''); setCatalogueCode(''); setEditingCatalogue(null); setNotice({ type: 'success', text: 'Đã lưu danh mục.' }); reloadList(); } catch (error: any) { showError(error); } };
  const disableCatalogue = async (item: CatalogueItem) => { if (!catalogue) return; const base = catalogue === 'department' ? '/api/auth/departments' : '/api/auth/job-titles'; try { const response = await fetch(`${base}/${item.id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${idToken}` } }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || 'Không thể ngừng sử dụng.'); setNotice({ type: 'success', text: data.message || 'Đã ngừng sử dụng.' }); reloadList(); } catch (error: any) { showError(error); } };
  const restoreCatalogue = async (item: CatalogueItem) => { if (!catalogue) return; const base = catalogue === 'department' ? '/api/auth/departments' : '/api/auth/job-titles'; try { const response = await fetch(`${base}/${item.id}`, { method: 'PATCH', headers: authHeaders(idToken), body: JSON.stringify({ name: item.name, code: item.code || '', isActive: true }) }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || 'Không thể khôi phục.'); setNotice({ type: 'success', text: 'Đã khôi phục danh mục.' }); reloadList(); } catch (error: any) { showError(error); } };
  const deleteCatalogue = async (item: CatalogueItem) => { if (!catalogue || !await appDialog.confirm(`Xóa hẳn “${item.name}”? Chỉ danh mục chưa gán cho nhân sự mới có thể xóa.`, { title: 'Xóa danh mục', confirmText: 'Xóa hẳn', tone: 'danger' })) return; const base = catalogue === 'department' ? '/api/auth/departments' : '/api/auth/job-titles'; try { const response = await fetch(`${base}/${item.id}?hard=1`, { method: 'DELETE', headers: { Authorization: `Bearer ${idToken}` } }); const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.error || 'Không thể xóa danh mục.'); setNotice({ type: 'success', text: data.message || 'Đã xóa danh mục.' }); reloadList(); } catch (error: any) { showError(error); } };
  const totalPages = Math.max(1, Math.ceil(total / pageSize)); const inputClass = 'w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-100';
  const renderAccountActions = (account: DirectoryAccount) => {
    const self = account.email === currentUserEmail;
    const locked = account.employmentStatus === 'SUSPENDED';
    const buttonClass = 'inline-flex min-h-[44px] min-w-[44px] items-center justify-center rounded-lg p-2 text-slate-600 hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-blue-600 disabled:opacity-30';

    return (
      <div className="flex flex-wrap items-center">
        <button type="button" onClick={() => setViewing(account)} title="Xem chi tiết" className={buttonClass}>
          <Eye className="h-4 w-4" aria-hidden="true" />
        </button>
        {canManage && <>
          {account.role !== 'BOT' && (
            <button type="button" onClick={() => openEdit(account)} title="Chỉnh sửa" className={buttonClass}>
              <Edit3 className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
          <button type="button" disabled={self} onClick={() => openResetPassword(account)} title="Đặt lại mật khẩu" className={buttonClass}>
            <KeyRound className="h-4 w-4" aria-hidden="true" />
          </button>
          {account.role !== 'BOT' && (
            <button type="button" disabled={self || account.employmentStatus === 'TERMINATED'} onClick={() => void updateStatus(account, locked ? 'ACTIVE' : 'SUSPENDED')} title={locked ? 'Mở khóa' : 'Khóa'} className={buttonClass}>
              {locked ? <Unlock className="h-4 w-4" aria-hidden="true" /> : <Lock className="h-4 w-4" aria-hidden="true" />}
            </button>
          )}
          <button type="button" disabled={self} onClick={() => setDeleteTarget(account)} title="Xóa" className={buttonClass}>
            <Trash2 className="h-4 w-4" aria-hidden="true" />
          </button>
        </>}
      </div>
    );
  };

  return <div className="space-y-5"><div className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-200 pb-5"><div><p className="text-xs font-bold uppercase tracking-[.14em] text-blue-600">FT Workspace</p><h2 className="mt-1 text-2xl font-extrabold text-slate-900">{isBotDirectory ? "Quản lý bot AI" : "Quản lý nhân viên"}</h2><p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{isBotDirectory ? "Xem tài khoản và trạng thái hoạt động của bot." : "Quản lý hồ sơ nhân sự, phân quyền hệ thống và trạng thái làm việc."}</p></div><div className="flex flex-wrap gap-2">{isAdmin && <><button onClick={() => { setCatalogue('department'); setEditingCatalogue(null); setCatalogueName(''); setCatalogueCode(''); }} className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm font-bold text-slate-700 hover:bg-slate-50"><Settings2 className="h-4 w-4"/>Phòng ban</button><button onClick={() => { setCatalogue('title'); setEditingCatalogue(null); setCatalogueName(''); setCatalogueCode(''); }} className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm font-bold text-slate-700 hover:bg-slate-50"><Settings2 className="h-4 w-4"/>Chức danh</button></>}{canManage && !isBotDirectory && <button onClick={openCreate} className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-blue-700"><Plus className="h-4 w-4"/>Thêm nhân viên</button>}</div></div>
  {notice && <div role="status" className={`flex items-center justify-between rounded-xl border px-4 py-3 text-sm ${notice.type === 'success' ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-rose-200 bg-rose-50 text-rose-800'}`}><span>{notice.text}</span><button onClick={() => setNotice(null)}><X className="h-4 w-4"/></button></div>}
  <div role="group" aria-label="Loại tài khoản" className="flex flex-wrap gap-2">
    {directoryOptions.map(({ id, label, Icon }) => (
      <button
        key={id}
        type="button"
        aria-pressed={directory === id}
        onClick={() => selectDirectory(id)}
        className={`inline-flex min-h-[44px] items-center gap-2 rounded-lg border px-4 text-sm font-bold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${directory === id
          ? 'border-blue-200 bg-blue-50 text-blue-800'
          : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'}`}
      >
        <Icon aria-hidden="true" className="h-4 w-4" />
        {label}
      </button>
    ))}
  </div>
  <section aria-label={isBotDirectory ? 'Danh sách bot AI' : 'Danh sách nhân viên'} aria-busy={loading} className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"><div className={`grid gap-3 border-b border-slate-100 p-4 ${isBotDirectory ? "lg:grid-cols-[minmax(0,2fr)_repeat(3,minmax(0,1fr))]" : "lg:grid-cols-[minmax(0,2fr)_repeat(4,minmax(0,1fr))]"}`}><label className="relative"><Search className="absolute left-3 top-3 h-4 w-4 text-slate-400"/><input value={search} onChange={e => setSearch(e.target.value)} aria-label={isBotDirectory ? "Tìm bot" : "Tìm nhân viên"} placeholder={isBotDirectory ? "Tìm tên bot hoặc email…" : "Tìm họ tên, email, mã nhân viên, điện thoại..."} className="w-full rounded-lg border border-slate-200 py-2.5 pl-9 pr-3 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"/></label><select value={departmentFilter} onChange={e => setDepartmentFilter(e.target.value)} className={inputClass}><option value="">Tất cả phòng ban</option>{departments.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select><select value={titleFilter} onChange={e => setTitleFilter(e.target.value)} className={inputClass}><option value="">Tất cả chức danh</option>{titles.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select>{!isBotDirectory && <select value={roleFilter} onChange={e => setRoleFilter(e.target.value)} className={inputClass}><option value="">Tất cả quyền hệ thống</option>{Object.entries(roleLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>}<select value={statusFilter} onChange={e => setStatusFilter(e.target.value)} className={inputClass}><option value="">Tất cả trạng thái</option>{Object.entries(isBotDirectory ? botStatusLabels : statusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></div>
  {isBotDirectory ? (
    loading ? (
      <p className="p-8 text-center text-sm text-slate-500">Đang tải danh sách bot AI...</p>
    ) : users.length ? (
      <ul className="grid gap-3 p-4 sm:grid-cols-2 xl:grid-cols-3">
        {users.map(bot => (
          <li key={bot.email} className="flex min-w-0 flex-col gap-3 rounded-lg border border-slate-200 bg-slate-50/60 p-4">
            <div className="flex items-start gap-3">
              <div className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-violet-100 text-violet-700">
                <Bot aria-hidden="true" className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <h3 className="break-words text-sm font-bold text-slate-900">{bot.name || bot.email}</h3>
                <p className="break-all text-xs text-slate-600">{bot.email}</p>
              </div>
            </div>
            {bot.jobTitle && <p className="text-sm text-slate-700">{bot.jobTitle.name}</p>}
            <div className="mt-auto flex flex-wrap items-center justify-between gap-1 border-t border-slate-200 pt-2">
              <span className={`rounded-full px-2.5 py-1 text-xs font-bold ${bot.employmentStatus === 'ACTIVE' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-200 text-slate-700'}`}>
                {botStatusLabels[bot.employmentStatus || 'ACTIVE']}
              </span>
              {renderAccountActions(bot)}
            </div>
          </li>
        ))}
      </ul>
    ) : (
      <p className="p-8 text-center text-sm text-slate-500">Không có bot AI phù hợp.</p>
    )
  ) : <>
  {/* Mobile Card List (<768px) */}
  <div className="md:hidden divide-y divide-slate-100">
    {loading ? (
      <div className="p-8 text-center text-sm text-slate-400">Đang tải danh sách nhân viên...</div>
    ) : users.length ? (
      users.map(user => {
        return (
          <div key={user.email} className="p-4 space-y-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="font-bold text-slate-800 text-sm truncate">{user.name || 'Chưa cập nhật'}</div>
                <div className="text-xs text-slate-500 truncate mt-0.5">{user.email}</div>
                {user.employeeCode && (
                  <div className="font-mono text-xs text-slate-600 mt-0.5">Mã: {user.employeeCode}</div>
                )}
              </div>
              <span className={`inline-flex shrink-0 rounded-full px-2.5 py-1 text-xs font-bold ${
                user.employmentStatus === 'ACTIVE' ? 'bg-emerald-50 text-emerald-700' :
                user.employmentStatus === 'SUSPENDED' ? 'bg-amber-50 text-amber-700' :
                user.employmentStatus === 'TERMINATED' ? 'bg-slate-100 text-slate-600' : 'bg-blue-50 text-blue-700'
              }`}>
                {statusLabels[user.employmentStatus || 'ACTIVE']}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-2 text-xs">
              <div>
                <span className="text-slate-600 dark:text-slate-400 block font-medium">Phòng ban</span>
                <span className="font-semibold text-slate-700 dark:text-slate-300 truncate block">
                  {user.departments?.length ? user.departments.map(item => item.name).join(', ') : user.department?.name || '—'}
                </span>
              </div>
              <div>
                <span className="text-slate-600 dark:text-slate-400 block font-medium">Chức danh</span>
                <span className="font-semibold text-slate-700 dark:text-slate-300 truncate block">{user.jobTitle?.name || '—'}</span>
              </div>
            </div>

            <div className="flex items-center justify-between pt-1 border-t border-slate-100">
              <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2.5 py-1 text-xs font-bold text-blue-700">
                <Shield className="h-3.5 w-3.5" />
                {accountRoleLabel(user.role)}
              </span>

              {renderAccountActions(user)}
            </div>
          </div>
        );
      })
    ) : (
      <div className="p-8 text-center text-sm text-slate-500">Không có nhân viên phù hợp.</div>
    )}
  </div>

  {/* Desktop Table (>=768px) */}
  <div className="hidden md:block overflow-x-auto"><table className="min-w-[1120px] w-full text-sm"><thead className="bg-slate-50 text-left text-xs font-bold uppercase tracking-wide text-slate-500"><tr>{['Họ tên, email','Mã nhân viên','Phòng ban','Chức danh','Quyền hệ thống','Trạng thái','Tác vụ'].map(head => <th key={head} className="px-4 py-3">{head}</th>)}</tr></thead><tbody className="divide-y divide-slate-100">{loading ? <tr><td colSpan={7} className="px-4 py-14 text-center text-slate-400">Đang tải danh sách nhân viên...</td></tr> : users.length ? users.map(user => { return <tr key={user.email} className="hover:bg-slate-50/70"><td className="px-4 py-3"><div className="font-bold text-slate-800">{user.name || 'Chưa cập nhật'}</div><div className="mt-0.5 text-xs text-slate-500">{user.email}</div></td><td className="px-4 py-3 font-mono text-xs text-slate-700">{user.employeeCode || '—'}</td><td className="px-4 py-3">{user.departments?.length ? user.departments.map(item => item.name).join(', ') : user.department?.name || '—'}</td><td className="px-4 py-3">{user.jobTitle?.name || '—'}</td><td className="px-4 py-3"><span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2.5 py-1 text-xs font-bold text-blue-700"><Shield className="h-3 w-3"/>{accountRoleLabel(user.role)}</span></td><td className="px-4 py-3"><span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-bold ${user.employmentStatus === 'ACTIVE' ? 'bg-emerald-50 text-emerald-700' : user.employmentStatus === 'SUSPENDED' ? 'bg-amber-50 text-amber-700' : user.employmentStatus === 'TERMINATED' ? 'bg-slate-100 text-slate-600' : 'bg-blue-50 text-blue-700'}`}>{statusLabels[user.employmentStatus || 'ACTIVE']}</span></td><td className="px-4 py-3">{renderAccountActions(user)}</td></tr>; }) : <tr><td colSpan={7} className="px-4 py-14 text-center text-slate-500">Không có nhân viên phù hợp.</td></tr>}</tbody></table></div></>}
  <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-4 py-3 text-sm text-slate-500"><span>Hiển thị {users.length ? (page - 1) * pageSize + 1 : 0}–{Math.min(page * pageSize, total)} / {total} {isBotDirectory ? 'bot AI' : 'nhân viên'}</span><div className="flex items-center gap-2"><button disabled={page <= 1} onClick={() => setPage(page - 1)} className="rounded-lg border px-3.5 py-2 min-h-[44px] font-bold text-xs disabled:opacity-40">Trước</button><span>Trang {page}/{totalPages}</span><button disabled={page >= totalPages} onClick={() => setPage(page + 1)} className="rounded-lg border px-3.5 py-2 min-h-[44px] font-bold text-xs disabled:opacity-40">Sau</button></div></footer></section>
  {employeeModal && <Dialog title={editing ? (isBotDirectory ? 'Chỉnh sửa bot AI' : 'Chỉnh sửa nhân viên') : 'Thêm nhân viên'} onClose={closeEmployeeModal} wide><form onSubmit={submitEmployee} className="space-y-5 p-6"><div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3"><Field label="Họ tên *"><input required value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} className={inputClass}/></Field><Field label="Mã nhân viên"><input value={draft.employeeCode} onChange={e => setDraft({ ...draft, employeeCode: e.target.value })} className={inputClass}/></Field><Field label="Email *"><input required type="email" disabled={!!editing && !isAdmin} value={draft.email} onChange={e => setDraft({ ...draft, email: e.target.value })} className={`${inputClass} disabled:bg-slate-100`}/>{editing && isAdmin && <span className="mt-1 block text-xs text-slate-500">Đổi email sẽ yêu cầu nhân sự đăng nhập lại.</span>}</Field><Field label="Điện thoại"><input value={draft.phone} onChange={e => setDraft({ ...draft, phone: e.target.value })} className={inputClass}/></Field><Field label="Phòng ban"><div className="grid max-h-32 grid-cols-2 gap-2 overflow-y-auto rounded-lg border border-slate-200 bg-white p-3"><span className="col-span-2 text-xs text-slate-500">Có thể chọn nhiều phòng ban.</span>{departments.filter(item => item.isActive || draft.departmentIds.includes(String(item.id))).map(item => <label key={item.id} className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={draft.departmentIds.includes(String(item.id))} onChange={event => setDraft({ ...draft, departmentIds: event.target.checked ? [...draft.departmentIds, String(item.id)] : draft.departmentIds.filter(id => id !== String(item.id)) })}/>{item.name}</label>)}</div>{isAdmin && <button type="button" onClick={() => { setCatalogue('department'); setEditingCatalogue(null); setCatalogueName(''); setCatalogueCode(''); }} className="mt-2 inline-flex items-center gap-1 text-xs font-bold text-blue-700 hover:text-blue-900"><Plus className="h-3.5 w-3.5"/>Tạo phòng ban mới</button>}</Field><Field label="Chức danh"><select value={draft.jobTitleId} onChange={e => setDraft({ ...draft, jobTitleId: e.target.value })} className={inputClass}><option value="">Chưa phân chức danh</option>{titles.filter(x => x.isActive || String(x.id) === draft.jobTitleId).map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select>{isAdmin && <button type="button" onClick={() => { setCatalogue('title'); setEditingCatalogue(null); setCatalogueName(''); setCatalogueCode(''); }} className="mt-2 inline-flex items-center gap-1 text-xs font-bold text-blue-700 hover:text-blue-900"><Plus className="h-3.5 w-3.5"/>Tạo chức danh mới</button>}</Field><Field label="Người quản lý"><select value={draft.managerEmail} onChange={e => setDraft({ ...draft, managerEmail: e.target.value })} className={inputClass}><option value="">Chưa thiết lập</option>{managerOptions.map(x => <option key={x.email} value={x.email}>{x.name || x.email}</option>)}</select></Field><Field label="Ngày bắt đầu"><input type="date" value={draft.startDate} onChange={e => setDraft({ ...draft, startDate: e.target.value })} className={inputClass}/></Field><Field label="Quyền hệ thống"><select value={draft.role} onChange={e => setDraft({ ...draft, role: e.target.value as UserRole })} className={inputClass}>{Object.entries(roleLabels).filter(([value]) => isAdmin || ['EMPLOYEE', 'VIEWER'].includes(value)).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></Field><Field label="Trạng thái"><select value={draft.employmentStatus} onChange={e => setDraft({ ...draft, employmentStatus: e.target.value as EmploymentStatus })} className={inputClass}>{Object.entries(statusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></Field></div><fieldset className="rounded-xl border border-blue-100 bg-blue-50/50 p-4"><legend className="px-1 text-sm font-bold text-slate-800">Phạm vi truy cập mô-đun</legend><p className="mb-3 text-xs text-slate-500">Các công cụ dùng chung được chọn sẵn. Chỉ Truyền thông, Khảo thí, Đào tạo số và Báo cáo thu chi cần cấp riêng; quản trị viên luôn có toàn quyền.</p><div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">{Object.entries(moduleLabels).map(([key, label]) => <label key={key} className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3.5 py-2.5 text-sm min-h-[44px] ${draft.role === 'ADMIN' ? 'border-slate-200 bg-slate-100 text-slate-500' : 'border-slate-200 bg-white text-slate-700 hover:border-blue-300'}`}><input type="checkbox" className="h-5 w-5 rounded border-slate-300" disabled={draft.role === 'ADMIN'} checked={draft.role === 'ADMIN' || hasDraftModule(draft.accessModules, key)} onChange={e => setDraft({ ...draft, accessModules: toggleDraftModule(draft.accessModules, key, e.target.checked) })}/><span>{label}</span></label>)}</div></fieldset><div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{!editing && <Field label="Mật khẩu khởi tạo *"><div className="relative"><input required minLength={8} type={showDraftPassword ? 'text' : 'password'} value={draft.password} onChange={e => setDraft({ ...draft, password: e.target.value })} className={`${inputClass} pr-10`}/><button type="button" onClick={() => setShowDraftPassword(value => !value)} aria-label={showDraftPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'} className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-2 text-slate-400 hover:text-blue-700 min-h-[44px] min-w-[44px] inline-flex items-center justify-center">{showDraftPassword ? <EyeOff className="h-4 w-4"/> : <Eye className="h-4 w-4"/>}</button></div></Field>}</div>{employeeFormError && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm font-semibold text-rose-700">{employeeFormError}</p>}<div className="flex justify-end gap-3 border-t pt-5"><button type="button" onClick={closeEmployeeModal} className="rounded-lg border px-4 py-2.5 text-sm font-bold min-h-[44px]">Hủy</button><button disabled={saving} className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-bold text-white min-h-[44px] disabled:opacity-50">{saving ? 'Đang lưu...' : editing ? 'Lưu thay đổi' : 'Thêm nhân viên'}</button></div></form></Dialog>}
  {viewing && <Dialog title={isBotDirectory ? "Thông tin bot AI" : "Thông tin nhân viên"} onClose={() => setViewing(null)}><div className="space-y-4 p-6"><div className="rounded-xl bg-blue-50 p-4"><div className="font-extrabold text-slate-900">{viewing.name}</div><div className="mt-1 text-sm text-slate-600">{viewing.email}</div></div><div className="grid gap-4 sm:grid-cols-2 text-sm">{!isBotDirectory && <><p><b className="block text-slate-500">Mã nhân viên</b>{viewing.employeeCode || '—'}</p><p><b className="block text-slate-500">Điện thoại</b>{viewing.phone || '—'}</p></>}<p><b className="block text-slate-500">Phòng ban</b>{viewing.departments?.length ? viewing.departments.map(item => item.name).join(', ') : viewing.department?.name || '—'}</p><p><b className="block text-slate-500">Chức danh</b>{viewing.jobTitle?.name || '—'}</p>{!isBotDirectory && <><p><b className="block text-slate-500">Người quản lý</b>{viewing.manager?.name || '—'}</p><p><b className="block text-slate-500">Ngày bắt đầu</b>{viewing.startDate || '—'}</p></>}<p><b className="block text-slate-500">Quyền hệ thống</b>{accountRoleLabel(viewing.role)}</p><p><b className="block text-slate-500">Trạng thái</b>{(isBotDirectory ? botStatusLabels : statusLabels)[viewing.employmentStatus || 'ACTIVE']}</p></div></div></Dialog>}
  {passwordTarget && <Dialog title={`Đặt lại mật khẩu · ${passwordTarget.name || passwordTarget.email}`} onClose={closeResetPassword}><div className="space-y-4 p-6"><Field label="Mật khẩu mới"><div className="relative"><input autoFocus autoComplete="new-password" aria-describedby="reset-password-hints" type={showResetPassword ? 'text' : 'password'} value={newPassword} onChange={e => { setNewPassword(e.target.value); setResetPasswordError(''); }} aria-invalid={!!resetPasswordError} className={`${inputClass} pr-10`}/><button type="button" onClick={() => setShowResetPassword(value => !value)} aria-label={showResetPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'} className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-blue-700">{showResetPassword ? <EyeOff className="h-4 w-4"/> : <Eye className="h-4 w-4"/>}</button></div></Field><button type="button" onClick={() => { setNewPassword(generateStrongPassword()); setShowResetPassword(true); setResetPasswordError(''); }} className="inline-flex min-h-[44px] items-center gap-1.5 text-sm font-bold text-blue-700 hover:text-blue-900"><Wand2 className="h-4 w-4" aria-hidden="true"/>Tạo mật khẩu mạnh</button><PasswordStrengthHints id="reset-password-hints" password={newPassword}/><p className="text-xs text-slate-500">Các phiên đăng nhập hiện tại của nhân viên sẽ bị thu hồi.</p>{resetPasswordError && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm font-semibold text-rose-700">{resetPasswordError}</p>}<div className="flex justify-end gap-3"><button onClick={closeResetPassword} className="rounded-lg border px-4 py-2.5 text-sm font-bold">Hủy</button><button disabled={saving || !newPassword.trim()} onClick={() => void resetPassword()} className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-bold text-white disabled:opacity-50">{saving ? 'Đang đặt lại...' : 'Đặt lại mật khẩu'}</button></div></div></Dialog>}
  {catalogue && <Dialog title={catalogue === 'department' ? 'Danh mục phòng ban' : 'Danh mục chức danh'} onClose={() => setCatalogue(null)} wide><div className="grid gap-6 p-6 lg:grid-cols-[360px_1fr]"><form onSubmit={saveCatalogue} className="rounded-xl border border-slate-200 p-4"><h4 className="font-bold">{editingCatalogue ? 'Chỉnh sửa' : 'Thêm mới'}</h4><div className="mt-4 space-y-3"><Field label="Tên"><input required value={catalogueName} onChange={e => setCatalogueName(e.target.value)} className={inputClass}/></Field>{catalogue === 'department' && <Field label="Mã phòng ban"><input value={catalogueCode} onChange={e => setCatalogueCode(e.target.value)} className={inputClass}/></Field>}<button className="w-full rounded-lg bg-blue-600 py-2.5 text-sm font-bold text-white">{editingCatalogue ? 'Lưu thay đổi' : 'Thêm danh mục'}</button>{editingCatalogue && <button type="button" onClick={() => { setEditingCatalogue(null); setCatalogueName(''); setCatalogueCode(''); }} className="w-full text-sm font-bold text-slate-600">Hủy chỉnh sửa</button>}</div></form><div className="overflow-hidden rounded-xl border border-slate-200"><div className="border-b bg-slate-50 px-4 py-3 text-sm font-bold">Danh sách hiện có</div>{(catalogue === 'department' ? departments : titles).map(item => <div key={item.id} className="flex items-center justify-between gap-3 border-b px-4 py-3 last:border-0"><div><p className="font-semibold">{item.name} {!item.isActive && <span className="ml-1 text-xs font-normal text-slate-400">Ngừng sử dụng</span>}</p>{catalogue === 'department' && item.code && <p className="text-xs text-slate-500">{item.code}</p>}</div><div className="flex gap-2"><button onClick={() => { setEditingCatalogue(item); setCatalogueName(item.name); setCatalogueCode(item.code || ''); }} className="rounded-md p-2 text-blue-600 hover:bg-blue-50" title="Sửa"><Edit3 className="h-4 w-4"/></button>{item.isActive ? <button onClick={() => void disableCatalogue(item)} className="rounded-md p-2 text-amber-600 hover:bg-amber-50" title="Ngừng sử dụng"><Lock className="h-4 w-4"/></button> : <button onClick={() => void restoreCatalogue(item)} className="rounded-md p-2 text-emerald-600 hover:bg-emerald-50" title="Khôi phục"><Unlock className="h-4 w-4"/></button>}<button onClick={() => void deleteCatalogue(item)} className="rounded-md p-2 text-rose-600 hover:bg-rose-50" title="Xóa hẳn"><Trash2 className="h-4 w-4"/></button></div></div>)}</div></div></Dialog>}
  <ConfirmModal isOpen={!!deleteTarget} onClose={() => setDeleteTarget(null)} onConfirm={deleteEmployee} title={isBotDirectory ? "Xóa bot AI" : "Xóa nhân viên"} message={`Bạn có chắc muốn xóa ${deleteTarget?.name || deleteTarget?.email || ''}? Thao tác này không thể hoàn tác.`} confirmText={isBotDirectory ? "Xóa bot AI" : "Xóa nhân viên"} type="danger"/>
  </div>;
}
