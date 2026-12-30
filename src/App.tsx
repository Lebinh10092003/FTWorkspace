import React, { Component, Suspense, lazy, useEffect, useMemo, useState } from 'react';
import { appDialog } from './components/AppDialog';
import { Bot, CalendarDays, ContactRound, Link2, Mail, Moon, Newspaper, QrCode, Presentation, TriangleAlert } from 'lucide-react';

import { Channel, UserRole } from './types';
import LoginModal from './components/LoginModal';
import InvigilationReminders from './components/examination/InvigilationReminders';
import WorkspaceHome from './components/home/WorkspaceHome';
import { readWorkspaceAppearance, WorkspaceAppearance } from './components/AppearanceSettings';
import WorkspaceAreaFrame from './components/layout/WorkspaceAreaFrame';
import ModuleShellHeader from './components/layout/ModuleShellHeader';
import { resolveDepartmentLayout } from './config/departmentLayout';
import { ADMINISTRATION_NAV, RESOURCES_NAV, areaForView, COMMUNICATION_TOOLS_NAV, filterModuleNav, SOCIAL_DASHBOARD_NAV, WorkspaceArea } from './config/workspaceNavigation';
import { normalizeSearchText } from './lib/searchText';

const lazyWithRecovery = <T extends React.ComponentType<any>>(loader: () => Promise<{ default: T }>) => lazy(async () => {
  const retryKey = `ft-workspace-lazy-reload:${window.location.pathname}`;
  try {
    const module = await loader();
    sessionStorage.removeItem(retryKey);
    return module;
  } catch (error) {
    if (!sessionStorage.getItem(retryKey)) {
      sessionStorage.setItem(retryKey, '1');
      window.location.reload();
      return new Promise<never>(() => {});
    }
    sessionStorage.removeItem(retryKey);
    throw error;
  }
});

const Dashboard = lazyWithRecovery(() => import('./components/social-dashboard/Dashboard'));
const MediaSummary = lazyWithRecovery(() => import('./components/social-dashboard/MediaSummary'));
const Posts = lazyWithRecovery(() => import('./components/social-dashboard/Posts'));
const Sync = lazyWithRecovery(() => import('./components/social-dashboard/Sync'));
const Config = lazyWithRecovery(() => import('./components/social-dashboard/Config'));
const PublishingCenter = lazyWithRecovery(() => import('./components/publishing/PublishingCenter'));
const AccountManagement = lazyWithRecovery(() => import('./components/social-dashboard/AccountManagement'));
const CompanyAccounts = lazyWithRecovery(() => import('./components/account-management/CompanyAccounts'));
const EmailTemplateBuilder = lazyWithRecovery(() => import('./components/email-builder/EmailTemplateBuilder'));
const SignatureBuilder = lazyWithRecovery(() => import('./components/email-builder/SignatureBuilder'));
const FinanceWorkspace = lazyWithRecovery(() => import('./components/digital-training/FinanceWorkspace'));
const ExaminationModule = lazyWithRecovery(() => import('./components/ExaminationModule'));
const InvigilationWorkspace = lazyWithRecovery(() => import('./components/examination/InvigilationWorkspace'));
const DigitalTraining = lazyWithRecovery(() => import('./components/digital-training/DigitalTraining'));
const TrainingAssessmentPublic = lazyWithRecovery(() => import('./components/digital-training/TrainingAssessmentPublic'));
const TrainingAssessmentWorkspace = lazyWithRecovery(() => import('./components/digital-training/TrainingAssessmentWorkspace'));
const QRCodeGenerator = lazyWithRecovery(() => import('./components/QRCodeGenerator'));
const Attendance = lazyWithRecovery(() => import('./components/Attendance'));
const FundingProposalBuilder = lazyWithRecovery(() => import('./components/documents/FundingProposalBuilder'));
const DocumentNumberGenerator = lazyWithRecovery(() => import('./components/documents/DocumentNumberGenerator'));
const ShortLinkGenerator = lazyWithRecovery(() => import('./components/documents/ShortLinkGenerator'));
const WeeklyReportCenter = lazyWithRecovery(() => import('./components/documents/WeeklyReportCenter'));
const NewsPostCenter = lazyWithRecovery(() => import('./components/news-posts/NewsPostCenter'));
const GmailAssistantCenter = lazyWithRecovery(() => import('./components/gmail/GmailAssistantCenter'));
const WorkSchedule = lazyWithRecovery(() => import('./components/WorkSchedule'));
const LandingStudio = lazyWithRecovery(() => import('./components/examination/LandingStudio'));
const CompetitionLandingPublic = lazyWithRecovery(() => import('./components/examination/CompetitionLandingPublic'));
const CompetitionHub = lazyWithRecovery(() => import('./components/examination/CompetitionHub'));
const GuestInvigilation = lazyWithRecovery(() => import('./components/examination/GuestInvigilation'));
const PublicExamRegistration = lazyWithRecovery(() => import('./components/examination/PublicExamRegistration'));
const CandidateLookupPublic = lazyWithRecovery(() => import('./components/examination/CandidateLookupPublic'));
const ChatbotAssistant = lazyWithRecovery(() => import('./components/chatbot/ChatbotAssistant'));
const ItemBag = lazyWithRecovery(() => import('./components/fun/ItemBag'));
// Hồ sơ cá nhân chỉ tải khi người dùng mở, không nằm trong gói tải ban đầu.
const AccountProfileModal = lazyWithRecovery(() => import('./components/AccountProfileModal'));
const OfficeWorkspace = lazyWithRecovery(() => import('./components/office/OfficeWorkspace'));
import { useOfficeHeartbeat } from './components/office/useOfficeHeartbeat';

type ViewMode = 'administration' | 'workspace' | 'office' | 'work-schedule' | 'social-dashboard' | 'communication-tools' | 'email-builder' | 'signature-builder' | 'examination' | 'examination-invigilation' | 'digital-training' | 'finance-report' | 'training-assessments' | 'training-assessment-public' | 'qr-generator' | 'short-link' | 'funding-proposal' | 'document-number' | 'weekly-report' | 'news-posts' | 'gmail-assistant' | 'competition-landing' | 'competition-landing-public' | 'competition-hub' | 'guest-invigilation' | 'public-exam-registration' | 'candidate-lookup-public' | 'attendance' | 'account-management' | 'resources';

const SOCIAL_TABS = ['dashboard', 'media', 'posts', 'publishing', 'sync', 'config'] as const;
type SocialTab = typeof SOCIAL_TABS[number];
const socialTabFromPath = (pathname: string): SocialTab => {
  const segment = pathname.replace(/^\/+|\/+$/g, '').split('/')[1] || 'dashboard';
  return (SOCIAL_TABS as readonly string[]).includes(segment) ? segment as SocialTab : 'dashboard';
};
const socialPathFor = (tab: string) => tab === 'dashboard' ? '/social-dashboard' : `/social-dashboard/${tab}`;

type AppUser = {
  uid: string;
  email: string;
  displayName: string;
  photoURL?: string | null;
  accessModules?: string[];
  jobTitle?: { id: number; name: string } | null;
  departments?: { id: number; name: string }[];
};

type StoredSession = {
  token: string;
  user: AppUser;
  role: UserRole;
};

const GUEST_USER: AppUser = {
  uid: 'guest',
  email: 'guest@ftsocial.com',
  displayName: 'Khách',
  photoURL: '',
};

const workspacePalettes: Record<WorkspaceAppearance['theme'], { background: string; card: string; panel: string; text: string; muted: string; surfaceText: string; surfaceMuted: string; accent: string; imageOverlay: string }> = {
  light: { background: '#F3F6FA', card: '#FFFFFF', panel: '#FFFFFF', text: '#0F1F33', muted: '#4A5B70', surfaceText: '#0F1F33', surfaceMuted: '#4A5B70', accent: '#0B72CE', imageOverlay: 'rgba(243,246,250,.85)' },
  dark: { background: 'linear-gradient(155deg,#080d16 0%,#0c1320 48%,#101a2b 100%)', card: '#141d2e', panel: '#0f1727', text: '#e9eff8', muted: '#94a6be', surfaceText: '#e9eff8', surfaceMuted: '#93a5bd', accent: '#5b9dff', imageOverlay: 'rgba(8,13,22,.82)' },
  blue: { background: 'linear-gradient(150deg,#eff6ff 0%,#dbeafe 48%,#e0f2fe 100%)', card: 'rgba(255,255,255,.78)', panel: 'rgba(239,246,255,.92)', text: '#172554', muted: '#475569', surfaceText: '#172554', surfaceMuted: '#475569', accent: '#2563eb', imageOverlay: 'rgba(219,234,254,.7)' },
  teal: { background: 'linear-gradient(150deg,#f0fdfa 0%,#ccfbf1 48%,#dff7f3 100%)', card: 'rgba(255,255,255,.8)', panel: 'rgba(240,253,250,.93)', text: '#134e4a', muted: '#4b6865', surfaceText: '#134e4a', surfaceMuted: '#4b6865', accent: '#0f9f95', imageOverlay: 'rgba(204,251,241,.7)' },
  mint: { background: 'linear-gradient(150deg,#f0fdf8 0%,#d1fae5 48%,#e6fff5 100%)', card: 'rgba(255,255,255,.8)', panel: 'rgba(240,253,248,.93)', text: '#14533f', muted: '#4f6b61', surfaceText: '#14533f', surfaceMuted: '#4f6b61', accent: '#10a875', imageOverlay: 'rgba(209,250,229,.7)' },
  green: { background: 'linear-gradient(150deg,#f0fdf4 0%,#dcfce7 50%,#d1fae5 100%)', card: 'rgba(255,255,255,.78)', panel: 'rgba(240,253,244,.92)', text: '#14532d', muted: '#4b6356', surfaceText: '#14532d', surfaceMuted: '#4b6356', accent: '#16a34a', imageOverlay: 'rgba(220,252,231,.7)' },
  sage: { background: 'linear-gradient(150deg,#f5f7f1 0%,#e8efdf 48%,#dce7cf 100%)', card: 'rgba(255,255,255,.8)', panel: 'rgba(245,247,241,.93)', text: '#364b2c', muted: '#66735e', surfaceText: '#364b2c', surfaceMuted: '#66735e', accent: '#73945a', imageOverlay: 'rgba(232,239,223,.72)' },
  yellow: { background: 'linear-gradient(150deg,#fffbeb 0%,#fef9c3 48%,#fef3c7 100%)', card: 'rgba(255,255,255,.82)', panel: 'rgba(255,251,235,.94)', text: '#713f12', muted: '#766752', surfaceText: '#713f12', surfaceMuted: '#766752', accent: '#ca8a04', imageOverlay: 'rgba(254,249,195,.7)' },
  beige: { background: 'linear-gradient(150deg,#faf6ef 0%,#f5eadb 48%,#efe0ca 100%)', card: 'rgba(255,255,255,.82)', panel: 'rgba(250,246,239,.94)', text: '#5d3d25', muted: '#766456', surfaceText: '#5d3d25', surfaceMuted: '#766456', accent: '#a26f3c', imageOverlay: 'rgba(245,234,219,.72)' },
  peach: { background: 'linear-gradient(150deg,#fff7ed 0%,#ffedd5 52%,#fef3c7 100%)', card: 'rgba(255,255,255,.8)', panel: 'rgba(255,247,237,.93)', text: '#7c2d12', muted: '#705c51', surfaceText: '#7c2d12', surfaceMuted: '#705c51', accent: '#ea580c', imageOverlay: 'rgba(255,237,213,.7)' },
  red: { background: 'linear-gradient(150deg,#fff7f5 0%,#ffdad8 45%,#ffead3 100%)', card: 'rgba(255,255,255,.82)', panel: 'rgba(255,247,245,.94)', text: '#762d2d', muted: '#765c5c', surfaceText: '#762d2d', surfaceMuted: '#765c5c', accent: '#d25353', imageOverlay: 'rgba(255,218,216,.7)' },
  pink: { background: 'linear-gradient(150deg,#fdf2f8 0%,#fce7f3 50%,#ffe4e6 100%)', card: 'rgba(255,255,255,.8)', panel: 'rgba(253,242,248,.93)', text: '#831843', muted: '#6b5560', surfaceText: '#831843', surfaceMuted: '#6b5560', accent: '#db2777', imageOverlay: 'rgba(252,231,243,.7)' },
  lavender: { background: 'linear-gradient(150deg,#faf5ff 0%,#ede9fe 48%,#f3e8ff 100%)', card: 'rgba(255,255,255,.8)', panel: 'rgba(250,245,255,.93)', text: '#4c1d95', muted: '#655a73', surfaceText: '#4c1d95', surfaceMuted: '#655a73', accent: '#7c3aed', imageOverlay: 'rgba(237,233,254,.7)' },
  navy: { background: 'linear-gradient(150deg,#eff4fa 0%,#dbe4f0 48%,#cbd5e1 100%)', card: 'rgba(255,255,255,.82)', panel: 'rgba(239,244,250,.94)', text: '#243554', muted: '#5f6b7d', surfaceText: '#243554', surfaceMuted: '#5f6b7d', accent: '#405b8c', imageOverlay: 'rgba(219,228,240,.72)' },
  gray: { background: 'linear-gradient(150deg,#f8fafc 0%,#f1f5f9 48%,#e2e8f0 100%)', card: 'rgba(255,255,255,.84)', panel: 'rgba(248,250,252,.95)', text: '#334155', muted: '#64748b', surfaceText: '#334155', surfaceMuted: '#64748b', accent: '#64748b', imageOverlay: 'rgba(241,245,249,.72)' },
  custom: { background: 'linear-gradient(150deg,color-mix(in srgb,var(--workspace-accent) 8%,white),color-mix(in srgb,var(--workspace-accent) 18%,white))', card: 'rgba(255,255,255,.8)', panel: 'rgba(255,255,255,.9)', text: '#172033', muted: '#64748b', surfaceText: '#172033', surfaceMuted: '#64748b', accent: '#8b5cf6', imageOverlay: 'rgba(255,255,255,.68)' },
};

function workspaceAppearanceStyle(appearance: WorkspaceAppearance): React.CSSProperties {
  const palette = workspacePalettes[appearance.theme];
  const accent = appearance.theme === 'custom' ? appearance.customColor : palette.accent;
  const canvas = appearance.backgroundImage
    ? `linear-gradient(${palette.imageOverlay},${palette.imageOverlay}),url("${appearance.backgroundImage}")`
    : palette.background;
  return {
    '--workspace-background': palette.background,
    '--workspace-canvas': canvas,
    '--workspace-card': palette.card,
    '--workspace-panel': palette.panel,
    '--workspace-text': palette.text,
    '--workspace-muted': palette.muted,
    '--workspace-surface-text': palette.surfaceText,
    '--workspace-surface-muted': palette.surfaceMuted,
    '--workspace-accent': accent,
  } as React.CSSProperties;
}

function readStoredSession(): StoredSession | null {
  try {
    const raw = localStorage.getItem('ft_auth_session');
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed?.token || !parsed?.user?.email) return null;
    return {
      token: String(parsed.token),
      user: parsed.user as AppUser,
      role: (parsed.role || 'EMPLOYEE') as UserRole,
    };
  } catch {
    return null;
  }
}

function userFromApi(value: any): AppUser {
  return {
    uid: String(value?.uid || value?.email || ''),
    email: String(value?.email || ''),
    displayName: String(value?.displayName || value?.name || value?.email || 'Người dùng'),
    photoURL: value?.photoURL || value?.picture || '',
    accessModules: Array.isArray(value?.accessModules) ? value.accessModules : [],
    jobTitle: value?.jobTitle || null,
    departments: Array.isArray(value?.departments) ? value.departments : value?.department ? [value.department] : [],
  };
}

function getInitialViewMode(): ViewMode {
  try {
    const params = new URLSearchParams(window.location.search);
    const viewParam = (params.get('view') || params.get('mode')) as ViewMode | null;
    if (viewParam) return viewParam;
  } catch {
    /* ignore search param parse error */
  }
  const path = window.location.pathname;
  if (path === '/office' || path === '/office/' || path.startsWith('/office')) return 'office';
  if (path.startsWith('/examination/invigilation')) return 'examination-invigilation';
  if (path === '/dang-ky-du-thi' || path === '/dang-ky-du-thi/') return 'public-exam-registration';
  if (path === '/khaothi/thongtinthisinh' || path === '/khaothi/thongtinthisinh/') return 'candidate-lookup-public';
  if (path === '/registration-forms' || path === '/registration-forms/') return 'examination';
  if (path.startsWith('/coi-thi/')) return 'guest-invigilation';
  if (path === '/cuoc-thi' || path === '/cuoc-thi/') return 'competition-hub';
  if (path.startsWith('/cuoc-thi/')) return 'competition-landing-public';
  if (path.startsWith('/training-assessment/')) return 'training-assessment-public';
  if (path.startsWith('/training-assessments')) return 'training-assessments';
  if (path.startsWith('/digital-training')) return 'digital-training';
  if (path.startsWith('/work-schedule')) return 'work-schedule';
  if (path.startsWith('/social-dashboard')) return 'social-dashboard';
  if (path.startsWith('/administration/employees')) return 'account-management';
  if (path.startsWith('/administration/attendance')) return 'attendance';
  if (path.startsWith('/administration/funding-proposal')) return 'funding-proposal';
  if (path.startsWith('/administration/document-number')) return 'document-number';
  if (path.startsWith('/administration/weekly-report')) return 'weekly-report';
  if (path.startsWith('/administration')) return 'work-schedule';
  if (path.startsWith('/communication-tools/email')) return 'email-builder';
  if (path.startsWith('/communication-tools/signature')) return 'signature-builder';
  if (path.startsWith('/communication-tools/qr')) return 'qr-generator';
  if (path.startsWith('/communication-tools/short-link')) return 'short-link';
  if (path.startsWith('/communication-tools/funding-proposal')) return 'funding-proposal';
  if (path.startsWith('/communication-tools/document-number')) return 'document-number';
  if (path.startsWith('/communication-tools/weekly-report')) return 'weekly-report';
  if (path.startsWith('/communication-tools/news-posts')) return 'news-posts';
  if (path.startsWith('/communication-tools/gmail')) return 'gmail-assistant';
  if (path.startsWith('/communication-tools/competition-landing')) return 'competition-landing';
  if (path.startsWith('/communication-tools')) return 'communication-tools';
  if (path === '/short-link' || path === '/short-link/') return 'short-link';
  if (path === '/funding-proposal' || path === '/funding-proposal/') return 'funding-proposal';
  if (path === '/document-number' || path === '/document-number/') return 'document-number';
  if (path === '/weekly-report' || path === '/weekly-report/') return 'weekly-report';
  if (path === '/news-posts' || path === '/news-posts/') return 'news-posts';
  if (path === '/gmail' || path === '/gmail/') return 'gmail-assistant';
  if (path === '/competition-landing' || path === '/competition-landing/') return 'competition-landing';
  if (path.startsWith('/finance-report')) return 'finance-report';
  if (path.startsWith('/signature-builder')) return 'signature-builder';
  if (path.startsWith('/email-builder')) return 'email-builder';
  if (path.startsWith('/examination')) return 'examination';
  if (path.startsWith('/qr-generator')) return 'qr-generator';
  if (path.startsWith('/attendance')) return 'attendance';
  if (path.startsWith('/account-management')) {
    // Bảng tài khoản công ty cũ (#company-accounts) đã chuyển sang Tài nguyên > Tài khoản nội bộ.
    if (window.location.hash === '#company-accounts') return 'resources';
    return 'account-management';
  }
  if (path.startsWith('/resources')) return 'resources';
  if (path === '/' || path === '') {
    try {
      if (localStorage.getItem('ft-workspace-view-preference') === '3d') {
        return 'office';
      }
    } catch {}
  }
  return 'workspace';
}

class ExaminationErrorBoundary extends Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="grid min-h-screen place-items-center bg-slate-50 p-6 text-slate-800">
          <div className="w-full max-w-xl rounded-xl border border-rose-200 bg-white p-6 shadow-sm">
            <h1 className="text-xl font-extrabold text-rose-700">Không thể tải mô-đun Khảo thí</h1>
            <p className="mt-2 text-sm text-slate-600">Hệ thống đã chặn lỗi để không hiển thị màn hình trắng.</p>
            <pre className="mt-4 overflow-auto rounded-lg bg-slate-950 p-4 text-xs text-rose-200">
              {this.state.error.message}
            </pre>
            <button
              onClick={() => this.setState({ error: null })}
              className="mt-5 rounded-lg bg-slate-900 px-4 py-2 text-sm font-bold text-white"
            >
              Thử tải lại mô-đun
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  const initialSession = useMemo(readStoredSession, []);
  const [workspaceOthersOpen, setWorkspaceOthersOpenState] = useState(() => {
    try { return localStorage.getItem('ft-workspace-others-open') === '1'; } catch { return false; }
  });
  const setWorkspaceOthersOpen = (open: boolean) => {
    setWorkspaceOthersOpenState(open);
    try { localStorage.setItem('ft-workspace-others-open', open ? '1' : '0'); } catch { /* per-browser convenience only */ }
  };
  const [user, setUser] = useState<AppUser>(initialSession?.user || GUEST_USER);
  const [idToken, setIdToken] = useState<string | null>(initialSession?.token || null);
  const [userRole, setUserRole] = useState<UserRole>(initialSession?.role || 'EMPLOYEE');
  const [authChecking, setAuthChecking] = useState(true);
  const [upcomingDuties, setUpcomingDuties] = useState(0);
  const [showLoginModal, setShowLoginModal] = useState(false);
  const [loginEmail, setLoginEmail] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [authError, setAuthError] = useState('');
  const [authLoading, setAuthLoading] = useState(false);
  const [showProfile, setShowProfile] = useState(false);
  // Trước đây thông báo này được đặt vào state nhưng không còn chỗ hiển thị (từ trang chủ mới), nên bấm vào mô-đun chưa có quyền thì không thấy gì.
  const setAccessNotice = (message: string) => { void appDialog.alert(message, { title: 'Chưa có quyền truy cập', tone: 'info' }); };
  const [appearance, setAppearance] = useState<WorkspaceAppearance>(readWorkspaceAppearance);

  const [viewMode, setViewModeState] = useState<ViewMode>(getInitialViewMode());
  const [activeTab, setActiveTab] = useState<SocialTab>(() => socialTabFromPath(window.location.pathname));
  const [channels, setChannels] = useState<Channel[]>([]);
  const [loading, setLoading] = useState(false);

  // Yesterday timesheet warning
  const [yesterdayWarning, setYesterdayWarning] = useState<{ show: boolean; date: string }>({ show: false, date: '' });
  const [dismissPermanent, setDismissPermanent] = useState(false);
  const [attendanceEditDate, setAttendanceEditDate] = useState('');

  const isGuest = !idToken || user.email === GUEST_USER.email;
  const normalisedEmployeeIdentity = [user.jobTitle?.name || '', ...(user.departments || []).map(item => item.name)]
    .join(' ');
  const normalisedEmployeeIdentityText = normalizeSearchText(normalisedEmployeeIdentity);
  const isAccountant = normalisedEmployeeIdentityText.includes('ke toan');
  const communicationModules = ['email-builder', 'signature-builder', 'qr-generator'];
  const hasModuleAccess = (module: string) => (
    userRole === 'ADMIN'
      ? true
      : module === 'social-dashboard'
      ? !isGuest
      : communicationModules.includes(module)
      ? communicationModules.some(item => (user.accessModules || []).includes(item))
      : (user.accessModules || []).includes(module)
  );
  const canViewFinance = !isGuest && hasModuleAccess('finance-report') && (userRole === 'ADMIN' || userRole === 'MANAGER' || isAccountant || normalisedEmployeeIdentity.includes('giam doc') || normalisedEmployeeIdentity.includes('quan ly'));
  const canEditFinance = canViewFinance && (userRole === 'ADMIN' || isAccountant);
  const moduleForView: Partial<Record<ViewMode, string>> = { 'social-dashboard': 'social-dashboard', attendance: 'attendance', 'email-builder': 'email-builder', 'signature-builder': 'signature-builder', 'qr-generator': 'qr-generator', 'competition-landing': 'examination', examination: 'examination', 'digital-training': 'digital-training', 'training-assessments': 'digital-training' };
  const canAccessView = (mode: ViewMode) => { if (mode === 'office') return !isGuest; if (mode === 'examination-invigilation') return !isGuest; if (mode === 'account-management') return userRole === 'ADMIN'; if (mode === 'finance-report') return canViewFinance; if (mode === 'administration' || mode === 'resources' || mode === 'work-schedule' || mode === 'communication-tools' || mode === 'social-dashboard' || mode === 'short-link' || mode === 'funding-proposal' || mode === 'document-number' || mode === 'weekly-report' || mode === 'news-posts' || mode === 'gmail-assistant') return !isGuest; if (isGuest) return false; const module = moduleForView[mode]; return !!module && hasModuleAccess(module); };
  const googleAccessToken = null;

  // Gắn nhịp online vào gốc ứng dụng
  useOfficeHeartbeat(idToken, !isGuest);
  useEffect(() => {
    if (isGuest || !idToken) { setUpcomingDuties(0); return; }
    let active = true;
    fetch('/api/examination/invigilation/my-shifts', { headers: { Authorization: `Bearer ${idToken}` }, cache: 'no-store' })
      .then(response => response.ok ? response.json() : { shifts: [] })
      .then(data => { if (active) setUpcomingDuties(Array.isArray(data.shifts) ? data.shifts.length : 0); })
      .catch(() => undefined);
    return () => { active = false; };
  }, [idToken, isGuest]);

  const persistSession = (token: string, nextUser: AppUser, role: UserRole) => {
    localStorage.setItem('ft_auth_session', JSON.stringify({ token, user: nextUser, role }));
  };

  const clearSession = () => {
    localStorage.removeItem('ft_auth_session');
    localStorage.removeItem('google_access_token');
  };

  useEffect(() => {
    let active = true;
    let retryTimer: number | undefined;
    // Chỉ đăng xuất khi máy chủ trả 401/403. Máy chủ bận (5xx) hay mất mạng thì giữ phiên đã lưu
    // và thử lại sau, để cán bộ, giám thị không bị văng ra giữa giờ thi (13/12/2026).
    const validateSession = async (attempt = 0) => {
      if (!idToken) {
        if (active) setAuthChecking(false);
        return;
      }
      let response: Response | null = null;
      try {
        response = await fetch('/api/auth/me', {
          headers: { Authorization: `Bearer ${idToken}` },
        });
      } catch {
        response = null;
      }
      if (!active) return;
      if (response && (response.status === 401 || response.status === 403)) {
        clearSession();
        setIdToken(null);
        setUser(GUEST_USER);
        setUserRole('EMPLOYEE');
        // Public pages remain accessible when a stored Workspace session expires.
        const publicViews: ViewMode[] = ['competition-hub', 'competition-landing-public', 'public-exam-registration', 'candidate-lookup-public', 'guest-invigilation', 'training-assessment-public'];
        if (!publicViews.includes(getInitialViewMode())) setViewModeState('workspace');
        setAuthChecking(false);
        return;
      }
      if (response?.ok) {
        try {
          const profile = await response.json();
          if (!active) return;
          const nextUser = userFromApi(profile);
          const nextRole = (profile.role || 'EMPLOYEE') as UserRole;
          setUser(nextUser);
          setUserRole(nextRole);
          persistSession(idToken, nextUser, nextRole);
          setAuthChecking(false);
          return;
        } catch {
          if (!active) return;
        }
      }
      // Máy chủ bận hoặc mất mạng: dùng phiên đã lưu, thử xác minh lại sau.
      setAuthChecking(false);
      if (attempt < 8) retryTimer = window.setTimeout(() => { void validateSession(attempt + 1); }, Math.min(60_000, 5_000 * 2 ** attempt));
    };
    void validateSession();
    return () => {
      active = false;
      if (retryTimer) window.clearTimeout(retryTimer);
    };
  }, []);

  useEffect(() => {
    const handleLocationChange = () => {
      const nextMode = getInitialViewMode();
      setViewModeState(nextMode);
      if (nextMode === 'social-dashboard') setActiveTab(socialTabFromPath(window.location.pathname));
    };
    window.addEventListener('popstate', handleLocationChange);
    return () => window.removeEventListener('popstate', handleLocationChange);
  }, []);

  const setViewMode = (requestedMode: ViewMode) => {
    const mode = requestedMode === 'administration' ? 'work-schedule' : requestedMode;
    setViewModeState(mode);
    const paths: Partial<Record<ViewMode, string>> = {
      workspace: '/',
      'examination-invigilation': '/examination/invigilation',
      'work-schedule': '/administration/work-schedule',
      'attendance': '/administration/attendance',
      'account-management': '/administration/employees',
      'communication-tools': '/communication-tools',
      'email-builder': '/communication-tools/email',
      'signature-builder': '/communication-tools/signature',
      'qr-generator': '/communication-tools/qr',
      'short-link': '/communication-tools/short-link',
      'funding-proposal': '/administration/funding-proposal',
      'document-number': '/administration/document-number',
      'weekly-report': '/administration/weekly-report',
      'news-posts': '/communication-tools/news-posts',
      'gmail-assistant': '/communication-tools/gmail',
      'competition-landing': '/communication-tools/competition-landing',
    };
    const path = paths[mode] || `/${mode}`;
    if (window.location.pathname !== path) window.history.pushState(null, '', path);
  };

  useEffect(() => {
    if (window.location.pathname.startsWith('/s/')) {
      const code = window.location.pathname.replace(/^\/s\//, '').replace(/\/+$/, '');
      if (code) {
        fetch(`/api/documents/short-links/resolve/${encodeURIComponent(code)}`)
          .then(res => res.json())
          .then(data => {
            if (data?.targetUrl) {
              window.location.replace(data.targetUrl);
            }
          })
          .catch(() => {});
        return;
      }
    }
    const legacyRoutes: Array<[string, string]> = [
      ['/digital-training/bndc', '/digital-training/quanlybndc'],
      ['/email-builder', '/communication-tools/email'],
      ['/signature-builder', '/communication-tools/signature'],
      ['/qr-generator', '/communication-tools/qr'],
      ['/registration-forms', '/examination/registration-forms'],
    ];
    const match = legacyRoutes.find(([legacy]) => window.location.pathname.startsWith(legacy));
    if (match) window.history.replaceState(null, '', `${match[1]}${window.location.search}${window.location.hash}`);
  }, []);

  useEffect(() => {
    if (authChecking || isGuest) return;
    const preloaders: Array<() => Promise<unknown>> = [
      () => import('./components/WorkSchedule'),
      ...(hasModuleAccess('examination') ? [() => import('./components/ExaminationModule')] : []),
      ...(hasModuleAccess('digital-training') ? [() => import('./components/digital-training/DigitalTraining'), () => import('./components/digital-training/TrainingAssessmentWorkspace')] : []),
      ...(hasModuleAccess('attendance') ? [() => import('./components/Attendance')] : []),
      ...(canViewFinance ? [() => import('./components/digital-training/FinanceWorkspace')] : []),
      ...(hasModuleAccess('social-dashboard') ? [() => import('./components/social-dashboard/Dashboard')] : []),
      ...(hasModuleAccess('email-builder') ? [() => import('./components/email-builder/EmailTemplateBuilder'), () => import('./components/QRCodeGenerator')] : []),
      () => import('./components/documents/WeeklyReportCenter'),
      ...(userRole === 'ADMIN' ? [() => import('./components/social-dashboard/AccountManagement')] : []),
    ];
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      for (const preload of preloaders) {
        if (cancelled) return;
        try { await preload(); } catch { /* The normal lazy loader retains its retry UI. */ }
        await new Promise(resolve => window.setTimeout(resolve, 120));
      }
    }, 500);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [authChecking, canViewFinance, isGuest, user.accessModules, userRole]);

  // Check yesterday timesheet warning when workspace loads
  useEffect(() => {
    if (authChecking || isGuest || !idToken) return;
    let active = true;
    const refreshWarning = (ignoreDismissed = false) => {
      if (!ignoreDismissed && sessionStorage.getItem('timesheet_dismiss_yesterday')) return;
      fetch('/api/attendance/timesheet/prefill', { headers: { Authorization: `Bearer ${idToken}` } })
        .then(r => r.json())
        .then((pf: any) => {
          if (!active) return;
          setYesterdayWarning(pf.yesterdayWarning
            ? { show: true, date: pf.yesterdayDate }
            : { show: false, date: pf.yesterdayDate || '' });
        })
        .catch(() => {});
    };
    const onTimesheetSaved = (event: Event) => {
      const savedDate = (event as CustomEvent<{ date?: string }>).detail?.date;
      setYesterdayWarning(previous => savedDate && savedDate === previous.date ? { ...previous, show: false } : previous);
      refreshWarning(true);
    };
    refreshWarning();
    window.addEventListener('ft-timesheet-saved', onTimesheetSaved);
    return () => {
      active = false;
      window.removeEventListener('ft-timesheet-saved', onTimesheetSaved);
    };
  }, [authChecking, isGuest, idToken]);

  const fmtDDMMYYYY = (iso: string) => { const [y, m, d] = iso.split('-'); return `${d}/${m}/${y}`; };

  const dismissYesterdayWarning = () => {
    setYesterdayWarning(prev => ({ ...prev, show: false }));
    if (dismissPermanent) sessionStorage.setItem('timesheet_dismiss_yesterday', '1');
  };

  const markYesterdayDayOff = async () => {
    dismissYesterdayWarning();
    try {
      await fetch('/api/attendance/timesheet/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` },
        body: JSON.stringify({ workDate: yesterdayWarning.date, isDayOff: true }),
      });
    } catch { /* ignore */ }
  };

  const editYesterdayTimesheet = () => {
    const targetDate = yesterdayWarning.date;
    dismissYesterdayWarning();
    setAttendanceEditDate(targetDate);
    setViewMode('attendance');
  };


  useEffect(() => {
    const updateAppearance = (event: Event) => setAppearance((event as CustomEvent<WorkspaceAppearance>).detail || readWorkspaceAppearance());
    const returnHomeFromLogo = (event: MouseEvent) => {
      const target = event.target as Element | null;
      const publicCompetition = ['competition-hub', 'competition-landing-public', 'public-exam-registration', 'candidate-lookup-public'].includes(getInitialViewMode());
      if (!publicCompetition && target?.closest('img[src="/logo.png"], img[src$="/logo.png"]')) setViewMode('workspace');
    };
    window.addEventListener('ft-appearance-change', updateAppearance);
    document.addEventListener('click', returnHomeFromLogo, true);
    return () => {
      window.removeEventListener('ft-appearance-change', updateAppearance);
      document.removeEventListener('click', returnHomeFromLogo, true);
    };
  }, []);

  useEffect(() => {
    const themeClasses = Object.keys(workspacePalettes).map(theme => `workspace-theme-${theme}`);
    const variables = workspaceAppearanceStyle(appearance) as Record<string, string>;
    document.body.classList.remove(...themeClasses);
    document.body.classList.add('workspace-app-theme', `workspace-theme-${appearance.theme}`);
    if (appearance.theme === 'dark') {
      document.documentElement.classList.add('dark');
      document.body.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
      document.body.classList.remove('dark');
    }
    Object.entries(variables).forEach(([property, value]) => {
      if (property.startsWith('--')) {
        document.body.style.setProperty(property, value);
        document.documentElement.style.setProperty(property, value);
      }
    });
    return () => {
      document.body.classList.remove('workspace-app-theme', 'dark', ...themeClasses);
      document.documentElement.classList.remove('dark');
      Object.keys(variables).forEach(property => {
        if (property.startsWith('--')) {
          document.body.style.removeProperty(property);
          document.documentElement.style.removeProperty(property);
        }
      });
    };
  }, [appearance]);

  const setSocialTab = (tab: string) => {
    const requestedTab = (SOCIAL_TABS as readonly string[]).includes(tab) ? tab as SocialTab : 'dashboard';
    const nextTab = isGuest && (requestedTab === 'sync' || requestedTab === 'config') ? 'dashboard' : requestedTab;
    setActiveTab(nextTab);
    setViewModeState('social-dashboard');
    const path = socialPathFor(nextTab);
    if (window.location.pathname !== path) window.history.pushState(null, '', path);
  };

  useEffect(() => {
    if (authChecking || viewMode === 'workspace' || viewMode === 'training-assessment-public' || viewMode === 'competition-landing-public' || viewMode === 'competition-hub' || viewMode === 'guest-invigilation' || viewMode === 'public-exam-registration' || viewMode === 'candidate-lookup-public' || viewMode === 'qr-generator' || viewMode === 'examination-invigilation') return;
    if (!canAccessView(viewMode)) {
      setViewModeState('workspace');
      window.history.replaceState(null, '', '/');
      if (isGuest) {
        setAuthError('Vui lòng đăng nhập để truy cập mô-đun.');
        setShowLoginModal(true);
      } else {
        setAccessNotice('Tài khoản của bạn chưa được cấp quyền truy cập mô-đun này.');
      }
      return;
    }
    if (viewMode === 'social-dashboard' && isGuest && (activeTab === 'sync' || activeTab === 'config')) {
      setActiveTab('dashboard');
      window.history.replaceState(null, '', socialPathFor('dashboard'));
    }
  }, [activeTab, authChecking, canViewFinance, isGuest, user.accessModules, userRole, viewMode]);

  // The rail lists business domains; the Workspace launcher is always reachable.
  const departmentLayout = isGuest ? null : resolveDepartmentLayout((user.departments || []).map(item => item.name), user.jobTitle?.name || '');
  const canAccessArea = (area: WorkspaceArea) => area.id === 'workspace' || area.id === 'office' || canAccessView(area.id as ViewMode);
  const openArea = (area: WorkspaceArea) => {
    if (area.id === 'workspace') { setViewMode('workspace'); return; }
    openProtectedView(area.id as ViewMode, area.id === 'social-dashboard' ? 'dashboard' : undefined);
  };

  // The tools area shares one horizontal menu across all of its screens.
  const administrationNav = ADMINISTRATION_NAV.filter(item => canAccessView(item.id as ViewMode));
  const communicationToolsNav = COMMUNICATION_TOOLS_NAV
    .filter(item => item.id === 'communication-tools' || canAccessView(item.id as ViewMode));

  const openProtectedView = (mode: ViewMode, tab?: string) => {
    if (!canAccessView(mode)) {
      if (isGuest) { setAuthError('Vui lòng đăng nhập để truy cập mô-đun.'); setShowLoginModal(true); }
      else setAccessNotice('Tài khoản của bạn chưa được cấp quyền truy cập mô-đun này.');
      return;
    }
    if (mode === 'social-dashboard' && tab) { setSocialTab(tab); return; }
    setViewMode(mode);
  };
  const handleCredentialsAuth = async (event: React.FormEvent) => {
    event.preventDefault();
    setAuthError('');
    setAuthLoading(true);
    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: loginEmail.trim(), password: loginPassword }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || 'Đăng nhập thất bại.');

      const token = String(body.token || '');
      const nextUser = userFromApi(body.user);
      const nextRole = (body.user?.role || 'EMPLOYEE') as UserRole;
      if (!token || !nextUser.email) throw new Error('Máy chủ trả về phiên đăng nhập không hợp lệ.');

      setIdToken(token);
      setUser(nextUser);
      setUserRole(nextRole);
      persistSession(token, nextUser, nextRole);
      setLoginPassword('');
      setShowLoginModal(false);
    } catch (error: any) {
      setAuthError(error.message || 'Đăng nhập thất bại.');
    } finally {
      setAuthLoading(false);
    }
  };

  const handleLogout = async () => {
    const token = idToken;
    clearSession();
    setIdToken(null);
    setUser(GUEST_USER);
    setUserRole('EMPLOYEE');
    setChannels([]);
    setViewMode('workspace');
    if (token) {
      fetch('/api/auth/logout', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      }).catch(() => undefined);
    }
  };

  const handleConnectGoogle = async () => {
    void appDialog.alert('Tính năng kết nối Google Sheets hiện chưa sẵn sàng.', { title: 'Kết nối Google Sheets', tone: 'info' });
    return false;
  };

  const handleRefreshChannels = async () => {
    if (!canAccessView('social-dashboard')) { setChannels([]); return; }
    const headers: HeadersInit = {};
    if (idToken) {
      headers['Authorization'] = `Bearer ${idToken}`;
    }
    const response = await fetch('/api/channels', { headers });
    if (response.status === 401) {
      if (idToken) {
        await handleLogout();
      }
      return;
    }
    if (!response.ok) throw new Error('Không thể tải danh sách kênh.');
    const list = await response.json();
    setChannels(Array.isArray(list) ? list : []);
  };

  useEffect(() => {
    setLoading(true);
    handleRefreshChannels()
      .catch(error => console.error('Lỗi lấy danh sách kênh:', error))
      .finally(() => setLoading(false));
  }, [idToken]);

  const openAccount = () => {
    if (isGuest) { setAuthError(''); setShowLoginModal(true); return; }
    setShowProfile(true);
  };

  const handleProfileSaved = (nextUser: AppUser) => {
    setUser(nextUser);
    if (idToken) persistSession(idToken, nextUser, userRole);
  };

  const handlePasswordChanged = (nextToken: string, nextUser: AppUser) => {
    setIdToken(nextToken);
    setUser(nextUser);
    persistSession(nextToken, nextUser, userRole);
  };
  const loginModal = (
    <LoginModal
      open={showLoginModal}
      onClose={() => setShowLoginModal(false)}
      onSubmit={handleCredentialsAuth}
      email={loginEmail}
      password={loginPassword}
      setEmail={setLoginEmail}
      setPassword={setLoginPassword}
      loading={authLoading}
      error={authError}
    />
  );

  const profileModal = showProfile ? (
    <Suspense fallback={null}>
      <AccountProfileModal open={showProfile} user={user} idToken={idToken} onClose={() => setShowProfile(false)} onSaved={handleProfileSaved} onTokenChanged={handlePasswordChanged}/>
    </Suspense>
  ) : null;
  const renderContent = (): React.ReactNode => {
  if (authChecking) {
    return (
      <div className="grid min-h-screen place-items-center bg-slate-50">
        <div className="flex flex-col items-center gap-4">
          <div className="h-12 w-12 rounded-2xl bg-gradient-to-tr from-blue-600 to-violet-600 shadow-lg animate-pulse" />
          <p className="text-sm font-semibold text-slate-500">Đang kiểm tra phiên đăng nhập...</p>
        </div>
      </div>
    );
  }

  // Khảo thí staff open the rooms inside the Khảo thí module; other invigilators get the standalone page.
  if (viewMode === 'examination-invigilation' && (isGuest || !canAccessView('examination'))) {
    return <>
      {isGuest ? <div className="grid min-h-screen place-items-center bg-slate-50"><div className="text-center"><h1 className="text-xl font-bold">Ca coi thi của tôi</h1><p className="my-4 text-slate-600">Đăng nhập bằng tài khoản nhân viên để mở phòng được phân công.</p><button type="button" onClick={() => setShowLoginModal(true)} className="rounded-xl bg-emerald-700 px-5 py-3 font-bold text-white">Đăng nhập Workspace</button></div></div>
        : <Suspense fallback={<div className="p-12 text-center">Đang mở ca thi…</div>}><InvigilationWorkspace token={idToken || ''} userName={user.displayName} onBack={() => setViewMode('workspace')} /></Suspense>}
      {loginModal}{profileModal}
    </>;
  }

  const yesterdayWarningModal = yesterdayWarning.show ? (
    <div className="fixed inset-0 z-[11000] grid place-items-center bg-slate-950/60 p-4 backdrop-blur-sm">
      <div role="alertdialog" aria-modal="true" aria-labelledby="timesheet-warning-title" className="w-full max-w-xl overflow-hidden rounded-3xl border border-amber-200 bg-white shadow-2xl">
        <div className="flex items-start gap-4 border-b border-amber-100 bg-amber-50 px-6 py-5">
          <div className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-amber-100 text-amber-700">
            <TriangleAlert className="h-6 w-6" />
          </div>
          <div className="min-w-0 flex-1">
            <h3 id="timesheet-warning-title" className="text-lg font-extrabold text-amber-950">Bạn chưa cập nhật công ca cho ngày {fmtDDMMYYYY(yesterdayWarning.date)}</h3>
            <p className="mt-1 text-sm leading-6 text-amber-800">Vui lòng cập nhật công ca để đảm bảo dữ liệu chấm công chính xác. Bạn cần chọn một thao tác bên dưới để tiếp tục.</p>
          </div>
        </div>
        <div className="px-6 py-5">
          <label className="flex items-center gap-2 text-xs font-bold text-slate-600">
            <input type="checkbox" checked={dismissPermanent} onChange={e => setDismissPermanent(e.target.checked)} className="h-3.5 w-3.5 rounded border-amber-400" />
            Không nhắc lại cảnh báo này
          </label>
          <div className="mt-5 grid gap-3 sm:grid-cols-3">
            <button type="button" autoFocus onClick={editYesterdayTimesheet} className="flex items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-bold text-white shadow transition hover:bg-blue-700">
              <CalendarDays className="h-5 w-5" /><span>Cập nhật ngay</span>
            </button>
            <button type="button" onClick={() => void markYesterdayDayOff()} className="flex items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 py-3 text-sm font-bold text-white shadow transition hover:bg-emerald-700">
              <Moon className="h-5 w-5" /><span>Hôm qua tôi nghỉ</span>
            </button>
            <button type="button" onClick={dismissYesterdayWarning} className="flex items-center justify-center gap-2 rounded-xl bg-slate-600 px-4 py-3 text-sm font-bold text-white shadow transition hover:bg-slate-700">
              <TriangleAlert className="h-5 w-5" /><span>Bỏ qua</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  ) : null;

  if (viewMode === 'workspace') {
    return (
      <>
        <WorkspaceHome
          user={user}
          userRole={userRole}
          idToken={idToken}
          isGuest={isGuest}
          canAccessView={canAccessView}
          onNavigate={(mode, tab) => {
            if (mode === 'social-dashboard' && tab) {
              setSocialTab(tab);
            } else {
              openProtectedView(mode as ViewMode);
            }
          }}
          onOpenCommandPalette={() => {
            window.dispatchEvent(new CustomEvent('toggle-command-palette'));
          }}
        />
        {loginModal}{profileModal}{yesterdayWarningModal}
      </>
    );
  }

  if (viewMode === 'office') {
    return (
      <>
        <Suspense fallback={<div className="flex h-[70vh] items-center justify-center text-slate-400">Đang nạp Văn phòng 3D...</div>}>
          <OfficeWorkspace
            idToken={idToken}
            isDark={workspacePalettes[readWorkspaceAppearance().theme]?.text !== '#0F1F33'}
            canAccessView={canAccessView}
            userName={user.displayName}
            userRole={userRole}
            photoURL={user.photoURL}
            isGuest={isGuest}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            onLogin={() => {
              setAuthError('');
              setShowLoginModal(true);
            }}
            onNavigate={(mode, tab) => {
              if (mode === 'social-dashboard' && tab) {
                setSocialTab(tab);
                openProtectedView('social-dashboard');
              } else {
                openProtectedView(mode as ViewMode);
              }
            }}
            onBackTo2D={() => {
              try { localStorage.setItem('ft-workspace-view-preference', '2d'); } catch {}
              setViewMode('workspace');
            }}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'communication-tools' && !canAccessView('communication-tools')) return null;

  if (viewMode === 'communication-tools') {
    const tools = [
      { mode: 'social-dashboard' as ViewMode, tab: 'publishing', title: 'Tổ Bot AI Truyền thông (Facebook)', description: 'Tổ 5 Bot AI Truyền thông: Săn tin, xử lý tư liệu, viết bài và tự động đăng Facebook.', icon: Bot, color: 'from-blue-600 to-indigo-700', allowed: canAccessView('social-dashboard') },
      { mode: 'email-builder' as ViewMode, title: 'Thiết kế Email', description: 'Tạo, quản lý mẫu Email và chữ ký dùng chung.', icon: Mail, color: 'from-pink-500 to-violet-600', allowed: canAccessView('email-builder') },
      { mode: 'signature-builder' as ViewMode, title: 'Tạo chữ ký Email', description: 'Tùy biến thông tin, mạng xã hội và sao chép chữ ký dùng cho Gmail hoặc Outlook.', icon: ContactRound, color: 'from-[#104581] to-[#1473D1]', allowed: canAccessView('signature-builder') },
      { mode: 'qr-generator' as ViewMode, title: 'Tạo mã QR', description: 'Tạo mã QR, kiểm tra đường dẫn và xuất poster truyền thông.', icon: QrCode, color: 'from-blue-600 to-cyan-500', allowed: canAccessView('qr-generator') },
      { mode: 'short-link' as ViewMode, title: 'Rút gọn liên kết', description: 'Tạo link rút gọn tùy chỉnh tên hoặc sinh mã ngẫu nhiên, theo dõi lượt nhấp và lấy mã QR.', icon: Link2, color: 'from-indigo-600 to-blue-500', allowed: canAccessView('short-link') },
      { mode: 'news-posts' as ViewMode, title: 'Đăng tin bài', description: 'Tự động hóa soạn thảo tin bài truyền thông sự kiện, đối tác và đồ họa khảo sát.', icon: Newspaper, color: 'from-blue-700 to-indigo-600', allowed: canAccessView('news-posts') },
      { mode: 'gmail-assistant' as ViewMode, title: 'Hộp thư AI', description: 'Nối Gmail cá nhân, tự động tóm tắt phân tích thư, nhắc việc và tạo bản nháp phản hồi.', icon: Mail, color: 'from-rose-500 to-red-600', allowed: canAccessView('gmail-assistant') },
      { mode: 'competition-landing' as ViewMode, title: 'Landing page', description: 'Tạo landing page từ mẫu, chỉnh sửa nội dung và công bố qua URL riêng.', icon: Presentation, color: 'from-[#001E40] to-[#0055DA]', allowed: canAccessView('competition-landing') },
    ].filter(tool => tool.allowed);
    return (
      <div className="ft-module-shell flex min-h-dvh flex-col bg-slate-50 font-sans">
        <ModuleShellHeader
          title="Bộ công cụ FermatTech"
          items={communicationToolsNav}
          activeId="communication-tools"
          onSelect={id => setViewMode(id as ViewMode)}
          ariaLabel="Điều hướng bộ công cụ FermatTech"
        />
        <main className="min-w-0 flex-1">
          <div className="ft-module-content mx-auto p-5 md:p-8">
            <div className="mb-7 max-w-2xl">
              <h2 className="text-3xl font-extrabold text-[#001e40]">Bạn muốn tạo gì?</h2>
              <p className="mt-2 text-slate-500">Các công cụ phục vụ thiết kế và phân phối nội dung truyền thông được gom vào một nơi.</p>
            </div>
            <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {tools.map(tool => { const Icon = tool.icon; return <button key={tool.mode} type="button" onClick={() => ('tab' in tool && tool.tab) ? openProtectedView(tool.mode, tool.tab as string) : setViewMode(tool.mode)} className="group rounded-3xl border border-slate-200 bg-white p-7 text-left shadow-sm transition hover:-translate-y-1 hover:border-blue-300 hover:shadow-xl"><span className={`grid h-14 w-14 place-items-center rounded-2xl bg-gradient-to-br ${tool.color} text-white shadow-lg`}><Icon className="h-7 w-7" /></span><h3 className="mt-5 text-xl font-extrabold text-slate-900">{tool.title}</h3><p className="mt-2 text-sm leading-6 text-slate-500">{tool.description}</p><span className="mt-6 block text-sm font-bold text-blue-600">Mở công cụ →</span></button>; })}
            </div>
          </div>
        </main>
        {loginModal}{profileModal}
      </div>
    );
  }

  if (viewMode === 'finance-report' && !canAccessView('finance-report')) return null;

  if (viewMode === 'work-schedule' && !canAccessView('work-schedule')) return null;

  if (viewMode === 'work-schedule' || viewMode === 'administration') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp Lịch làm việc...</div>}>
          <WorkSchedule
            administrationNav={administrationNav}
            onNavSelect={id => openProtectedView(id as ViewMode)}
            idToken={idToken || ''}
            onBackToWorkspace={() => setViewMode('workspace')}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            userName={user.displayName}
            userEmail={user.email}
            userRole={userRole}
            photoURL={user.photoURL}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'finance-report') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp Tài chính, kế toán...</div>}>
          <FinanceWorkspace
            onBackToWorkspace={() => setViewMode('workspace')}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            userName={user.displayName}
            userRole={userRole}
            photoURL={user.photoURL}
            idToken={idToken || ''}
            canEdit={canEditFinance}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'resources') {
    if (isGuest) return null;
    return (
      <>
        <div className="ft-module-shell flex min-h-dvh flex-col font-sans">
          <ModuleShellHeader
            eyebrow="Tài nguyên dùng chung"
            title="Tài nguyên"
            items={RESOURCES_NAV}
            activeId="internal-accounts"
            onSelect={() => undefined}
            ariaLabel="Điều hướng Tài nguyên"
          />
          <main className="min-w-0 flex-1">
            <div className="ft-module-content mx-auto p-5 md:p-7"><Suspense fallback={<div className="py-16 text-center text-sm text-slate-500">Đang tải...</div>}><CompanyAccounts idToken={idToken || ''} canDelete={userRole === 'ADMIN'} /></Suspense></div>
          </main>
        </div>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'account-management') {
    if (userRole !== 'ADMIN') return null;
    return (
      <>
        <div className="ft-module-shell flex min-h-dvh flex-col font-sans">
          <ModuleShellHeader
            eyebrow="Hành chính"
            title="Quản lý nhân viên"
            items={administrationNav}
            activeId="account-management"
            onSelect={id => setViewMode(id as ViewMode)}
            ariaLabel="Điều hướng Quản lý nhân viên"
          />
          <main className="min-w-0 flex-1">
            <div className="ft-module-content mx-auto p-5 md:p-7"><Suspense fallback={<div className="py-16 text-center text-sm text-slate-500">Đang tải...</div>}><AccountManagement idToken={idToken || ''} userRole={userRole} /></Suspense></div>
          </main>
        </div>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'guest-invigilation') {
    const guestToken = window.location.pathname.replace(/^\/coi-thi\//, '').split('/')[0];
    return (
      <Suspense fallback={<div className="grid min-h-dvh place-items-center bg-slate-50 text-sm font-semibold text-slate-500">Đang mở phòng thi...</div>}>
        <GuestInvigilation token={guestToken} />
      </Suspense>
    );
  }

  if (viewMode === 'competition-hub') {
    return (
      <Suspense fallback={<div className="grid min-h-dvh place-items-center bg-[#050c22] text-sm font-semibold text-slate-300">Đang mở danh sách cuộc thi...</div>}>
        <CompetitionHub />
      </Suspense>
    );
  }

  if (viewMode === 'competition-landing-public') {
    const slug = window.location.pathname.replace(/^\/cuoc-thi\//, '').split('/')[0];
    return (
      <Suspense fallback={<div className="grid min-h-dvh place-items-center bg-slate-50 text-sm font-semibold text-slate-500">Đang mở trang giới thiệu...</div>}>
        <CompetitionLandingPublic slug={slug} />
      </Suspense>
    );
  }

  if (viewMode === 'public-exam-registration') {
    return <Suspense fallback={<div className="grid min-h-dvh place-items-center bg-slate-50 text-sm font-semibold text-slate-500">Đang mở trang đăng ký...</div>}><PublicExamRegistration /></Suspense>;
  }

  if (viewMode === 'candidate-lookup-public') {
    return <Suspense fallback={<div className="grid min-h-dvh place-items-center bg-slate-50 text-sm font-semibold text-slate-500">Đang mở trang tra cứu...</div>}><CandidateLookupPublic /></Suspense>;
  }

  if (viewMode === 'training-assessment-public') {
    const slug = window.location.pathname.replace(/^\/training-assessment\//, '').split('/')[0];
    return (
      <Suspense fallback={<div className="grid min-h-screen place-items-center bg-slate-50">Đang mở bài đánh giá...</div>}>
        <TrainingAssessmentPublic slug={slug} idToken={idToken || ''} />
      </Suspense>
    );
  }

  if (viewMode === 'training-assessments' && !canAccessView('training-assessments')) {
    return (
      <div className="grid min-h-screen place-items-center bg-slate-50 p-6 text-slate-800">
        <div className="w-full max-w-xl rounded-2xl border border-amber-200 bg-white p-6 shadow-sm">
          <h1 className="text-xl font-extrabold text-[#001e40]">Chưa thể mở Bài kiểm tra cuối khóa tập huấn</h1>
          <p className="mt-2 text-sm text-slate-600">
            {authChecking ? 'Đang kiểm tra quyền truy cập…' : isGuest ? 'Vui lòng đăng nhập để truy cập mô-đun này.' : 'Tài khoản của bạn chưa được cấp quyền Đào tạo số.'}
          </p>
          <button onClick={() => setViewMode('workspace')} className="mt-5 ft-btn ft-btn-secondary">Quay lại Workspace</button>
        </div>
        {loginModal}{profileModal}
      </div>
    );
  }

  if (viewMode === 'training-assessments') {
    return (
      <>
        <Suspense fallback={<div className="grid min-h-screen place-items-center bg-slate-50">Đang mở Bài kiểm tra cuối khóa tập huấn...</div>}>
          <TrainingAssessmentWorkspace
            onBackToWorkspace={() => setViewMode('workspace')}
            onOpenDigitalTraining={() => setViewMode('digital-training')}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            userName={user.displayName}
            userRole={userRole}
            photoURL={user.photoURL}
            idToken={idToken || ''}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'competition-landing') {
    return (
      <div className="ft-module-shell flex min-h-dvh flex-col bg-slate-50 font-sans">
        <ModuleShellHeader
          eyebrow="Bộ công cụ FermatTech"
          title="Landing page"
          items={communicationToolsNav}
          activeId="competition-landing"
          onSelect={id => setViewMode(id as ViewMode)}
          ariaLabel="Điều hướng bộ công cụ FermatTech"
        />
        <main className="ft-module-content mx-auto max-w-7xl p-5 md:p-8">
          <Suspense fallback={<div className="py-16 text-center text-sm font-semibold text-slate-500">Đang nạp công cụ...</div>}>
            <LandingStudio idToken={idToken || ''} />
          </Suspense>
        </main>
        {loginModal}{profileModal}
      </div>
    );
  }

  if (viewMode === 'qr-generator') {
    return (
      <Suspense fallback={<div className="grid h-screen place-items-center bg-[#f7f4ee]">Đang nạp Trình tạo mã QR...</div>}>
        <QRCodeGenerator
          onBackToWorkspace={() => setViewMode('communication-tools')}
          backLabel="Bộ công cụ FermatTech"
          navItems={communicationToolsNav}
          onNavSelect={id => setViewMode(id as ViewMode)}
        />
      </Suspense>
    );
  }

  if (viewMode === 'short-link' && !canAccessView('short-link')) return null;

  if (viewMode === 'short-link') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp công cụ Rút gọn liên kết...</div>}>
          <ShortLinkGenerator
            idToken={idToken || ''}
            userEmail={user.email}
            userRole={userRole}
            onNavSelect={id => setViewMode(id as ViewMode)}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'funding-proposal' && !canAccessView('funding-proposal')) return null;

  if (viewMode === 'funding-proposal') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp Phiếu đề xuất kinh phí...</div>}>
          <FundingProposalBuilder
            navItems={administrationNav}
            idToken={idToken || ''}
            userName={user.displayName}
            userRole={userRole}
            photoURL={user.photoURL}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            onNavSelect={id => setViewMode(id as ViewMode)}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'document-number' && !canAccessView('document-number')) return null;

  if (viewMode === 'document-number') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp Trình tạo số Công văn...</div>}>
          <DocumentNumberGenerator
            navItems={administrationNav}
            idToken={idToken || ''}
            userName={user.displayName}
            userRole={userRole}
            photoURL={user.photoURL}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            onNavSelect={id => setViewMode(id as ViewMode)}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'weekly-report' && !canAccessView('weekly-report')) return null;

  if (viewMode === 'weekly-report') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp Báo cáo cuối tuần...</div>}>
          <WeeklyReportCenter
            navItems={administrationNav}
            idToken={idToken || ''}
            userName={user.displayName}
            userEmail={user.email}
            userRole={userRole}
            photoURL={user.photoURL}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            onNavSelect={id => setViewMode(id as ViewMode)}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'news-posts' && !canAccessView('news-posts')) return null;

  if (viewMode === 'news-posts') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp mô-đun Đăng tin bài...</div>}>
          <NewsPostCenter
            idToken={idToken || ''}
            userName={user.displayName}
            userEmail={user.email}
            userRole={userRole}
            photoURL={user.photoURL}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            onNavSelect={id => setViewMode(id as ViewMode)}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'gmail-assistant' && !canAccessView('gmail-assistant')) return null;

  if (viewMode === 'gmail-assistant') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50 dark:bg-slate-900 text-slate-600 dark:text-slate-300">Đang nạp Hộp thư AI...</div>}>
          <GmailAssistantCenter
            idToken={idToken || ''}
            userName={user.displayName}
            userEmail={user.email}
            userRole={userRole}
            photoURL={user.photoURL}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            onNavSelect={id => setViewMode(id as ViewMode)}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'attendance' && isGuest) return null;

  if (viewMode === 'attendance') {
    return (
      <Suspense fallback={<div className="grid h-screen place-items-center bg-[#f3f5f1]">Đang nạp mô-đun Công ca...</div>}>
        <Attendance
          idToken={idToken || ''}
          userName={user.displayName}
          userEmail={user.email}
          userRole={userRole}
          photoURL={user.photoURL}
          onAccountClick={openAccount}
          onLogout={handleLogout}
          initialEditDate={attendanceEditDate}
          onInitialEditOpened={() => setAttendanceEditDate('')}
          administrationNav={administrationNav}
          onNavSelect={id => openProtectedView(id as ViewMode)}
        />
      </Suspense>
    );
  }

  if (viewMode === 'signature-builder' && !canAccessView('signature-builder')) return null;

  if (viewMode === 'signature-builder') {
    return <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp Trình tạo chữ ký...</div>}><SignatureBuilder onBack={() => setViewMode('communication-tools')} userName={user.displayName} userEmail={user.email} jobTitle={user.jobTitle?.name} /></Suspense>;
  }

  if (viewMode === 'email-builder' && !canAccessView('email-builder')) return null;

  if (viewMode === 'email-builder') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp Trình tạo Email...</div>}>
          <EmailTemplateBuilder
            onBackToWorkspace={() => setViewMode('communication-tools')}
            backLabel="Bộ công cụ FermatTech"
            onAccountClick={openAccount}
            onLogout={handleLogout}
            isGuest={isGuest}
            userName={user.displayName}
            userRole={userRole}
            photoURL={user.photoURL}
            userEmail={user.email}
            onOpenSignatureBuilder={() => setViewMode('signature-builder')}
            navItems={communicationToolsNav}
            onNavSelect={id => setViewMode(id as ViewMode)}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'digital-training' && !canAccessView('digital-training')) return null;

  if (viewMode === 'digital-training') {
    return (
      <>
        <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp mô-đun Công nghệ & đào tạo số...</div>}>
          <DigitalTraining
            onBackToWorkspace={() => setViewMode('workspace')}
            onOpenTrainingAssessment={() => setViewMode('training-assessments')}
            onAccountClick={openAccount}
            onLogout={handleLogout}
            isGuest={isGuest}
            userName={user.displayName}
            userRole={userRole}
            photoURL={user.photoURL}
            jobTitle={user.jobTitle?.name}
            departmentNames={(user.departments || []).map((item) => item.name)}
            accessModules={user.accessModules || []}
            idToken={idToken || ''}
          />
        </Suspense>
        {loginModal}{profileModal}
      </>
    );
  }

  if (viewMode === 'examination' && !canAccessView('examination')) return null;

  if (viewMode === 'examination' || viewMode === 'examination-invigilation') {
    return (
      <>
        <ExaminationErrorBoundary>
          <Suspense fallback={<div className="grid h-screen place-items-center bg-slate-50">Đang nạp mô-đun Khảo thí...</div>}>
            <ExaminationModule
              onBackToWorkspace={() => setViewMode('workspace')}
              userName={user.displayName}
              userEmail={user.email}
              photoURL={user.photoURL}
              idToken={idToken}
              googleAccessToken={googleAccessToken}
              userRole={userRole}
              isGuest={isGuest}
              onAccountClick={openAccount}
              onLogout={handleLogout}
            />
          </Suspense>
        </ExaminationErrorBoundary>
        {loginModal}{profileModal}
      </>
    );
  }

  if (!canAccessView('social-dashboard')) return null;
  if (isGuest && (activeTab === 'sync' || activeTab === 'config')) return null;

  return (
    <div className="ft-module-shell flex h-screen flex-col overflow-hidden font-sans">
      <ModuleShellHeader
        title="Truyền thông"
        items={filterModuleNav(SOCIAL_DASHBOARD_NAV, { member: !isGuest })}
        activeId={activeTab}
        onSelect={setSocialTab}
        ariaLabel="Điều hướng Truyền thông"
      />
      <main className="flex-1 overflow-y-auto"><div className="ft-module-content px-5 py-6 md:px-7 md:py-7">
        {loading ? (
          <div className="grid h-full place-items-center text-sm font-semibold text-slate-500">Đang tải dữ liệu...</div>
        ) : (
          <div className="max-w-[1600px] mx-auto">
            <Suspense fallback={<div className="grid min-h-[60vh] place-items-center text-sm font-semibold text-slate-500">Đang tải mô-đun...</div>}>
              {activeTab === 'dashboard' && (
                <Dashboard idToken={idToken || ''} googleAccessToken={googleAccessToken} channels={channels} onOpenConfig={() => setActiveTab('config')} />
              )}
              {activeTab === 'media' && <MediaSummary idToken={idToken || ''} channels={channels} />}
              {activeTab === 'posts' && <Posts idToken={idToken || ''} channels={channels} />}
              {activeTab === 'publishing' && (
                <PublishingCenter
                  idToken={idToken || ''}
                  userName={user.displayName}
                  userEmail={user.email}
                  userRole={userRole}
                  canUseAssistant={userRole === 'ADMIN' || (user.accessModules || []).includes('social-dashboard')}
                />
              )}
              {activeTab === 'sync' && (
                <Sync
                  idToken={idToken || ''}
                  googleAccessToken={googleAccessToken}
                  channels={channels}
                  userRole={userRole}
                  onRefreshChannels={handleRefreshChannels}
                  onConnectGoogle={handleConnectGoogle}
                />
              )}
              {activeTab === 'config' && (
                <Config
                  idToken={idToken || ''}
                  googleAccessToken={googleAccessToken}
                  userRole={userRole}
                  onConnectGoogle={handleConnectGoogle}
                  showUserManagement={false}
                  onChannelsChanged={handleRefreshChannels}
                />
              )}
            </Suspense>
          </div>
        )}
      </div>
      </main>
      {loginModal}{profileModal}
    </div>
  );
  };

  // Public landing pages, 3D office and the session splash stay chrome-free.
  // The 3D office takes full-bleed viewport without 2D sidebar clutter.
  // Every other screen gets the shared rail and command palette.
  const content = renderContent();
  const isEmbedMode = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('embed') === '1';
  const chromeLessViews: ViewMode[] = ['office', 'competition-landing-public', 'competition-hub', 'guest-invigilation', 'public-exam-registration', 'candidate-lookup-public', 'training-assessment-public'];
  const framedContent = authChecking || chromeLessViews.includes(viewMode) || isEmbedMode ? content : (
    <WorkspaceAreaFrame
      activeAreaId={areaForView(viewMode)}
      canAccess={canAccessArea}
      onSelect={openArea}
      layout={departmentLayout}
      userName={user.displayName}
      userRole={userRole}
      onAccountClick={openAccount}
      account={{
        userName: user.displayName,
        userRole,
        photoURL: user.photoURL,
        isGuest,
        onAccountClick: openAccount,
        onLogout: handleLogout,
        onLogin: () => {
          setAuthError('');
          setShowLoginModal(true);
        },
      }}
    >
      {content}
    </WorkspaceAreaFrame>
  );
  const publicViews: ViewMode[] = ['competition-landing-public', 'competition-hub', 'guest-invigilation', 'public-exam-registration', 'candidate-lookup-public', 'training-assessment-public'];

  const handleChatbotNavigate = (targetPath: string) => {
    const cleanPath = targetPath.split('?')[0].split('#')[0].replace(/^\/+|\/+$/g, '');
    const pathToView: Record<string, ViewMode> = {
      '': 'workspace',
      'office': 'office',
      'work-schedule': 'work-schedule',
      'attendance': 'attendance',
      'social-dashboard': 'social-dashboard',
      'account-management': 'account-management',
      'resources': 'resources',
      'finance-report': 'finance-report',
      'examination': 'examination',
      'digital-training': 'digital-training',
      'communication-tools': 'communication-tools',
      'communication-tools/weekly-report': 'weekly-report',
      'communication-tools/news-posts': 'news-posts',
      'news-posts': 'news-posts',
      'communication-tools/gmail': 'gmail-assistant',
      'gmail': 'gmail-assistant',
      'communication-tools/email-builder': 'email-builder',
      'communication-tools/signature-builder': 'signature-builder',
      'communication-tools/qr-generator': 'qr-generator',
      'communication-tools/short-link': 'short-link',
      'short-link': 'short-link',
      'administration': 'work-schedule',
      'administration/work-schedule': 'work-schedule',
      'administration/attendance': 'attendance',
      'administration/employees': 'account-management',
      'administration/funding-proposal': 'funding-proposal',
      'administration/document-number': 'document-number',
      'administration/weekly-report': 'weekly-report',
      'communication-tools/funding-proposal': 'funding-proposal',
      'communication-tools/document-number': 'document-number',
      'communication-tools/competition-landing': 'competition-landing',
    };
    const targetMode = pathToView[cleanPath];
    if (targetMode) {
      setViewMode(targetMode);
    } else {
      window.location.href = targetPath;
    }
  };

  return (
    <>
      {framedContent}
      {!authChecking && !isGuest && idToken && !publicViews.includes(viewMode) && (
        <>
          <InvigilationReminders key={user.email} token={idToken} email={user.email} canPreview={userRole === 'ADMIN' || userRole === 'MANAGER'} />
          <Suspense fallback={null}>
            {/* Trang Agent truyền thông đã có khung chat riêng: ẩn 2 nút nổi để không đè bảng Quy tắc/ô nhập. */}
            {activeTab !== 'publishing' && (
              <>
                {viewMode !== 'office' && <ItemBag />}
                <ChatbotAssistant
                  token={idToken}
                  userName={user.displayName}
                  userEmail={user.email}
                  userRole={userRole}
                  onNavigate={handleChatbotNavigate}
                />
              </>
            )}
          </Suspense>
        </>
      )}
    </>
  );
}
