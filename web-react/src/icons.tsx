// Inline Lucide icons as React components (no extra dependency).
type P = { className?: string };
const S = (props: P & { children: React.ReactNode }) => (
  <svg
    xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={2}
    strokeLinecap="round"
    strokeLinejoin="round"
    className={props.className}
  >
    {props.children}
  </svg>
);

export const IconMic = (p: P) => (
  <S {...p}>
    <path d="M12 19v3" />
    <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
    <rect x="9" y="2" width="6" height="13" rx="3" />
  </S>
);

export const IconSend = (p: P) => (
  <S {...p}>
    <path d="m5 12 7-7 7 7" />
    <path d="M12 19V5" />
  </S>
);

export const IconStop = (p: P) => (
  <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className={p.className}>
    <rect x="6" y="6" width="12" height="12" rx="2.5" />
  </svg>
);

export const IconSpinner = (p: P) => (
  <S {...p}>
    <path d="M21 12a9 9 0 1 1-6.219-8.56" />
  </S>
);

export const IconTrash = (p: P) => (
  <S {...p}>
    <path d="M3 6h18" />
    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
    <line x1="10" y1="11" x2="10" y2="17" />
    <line x1="14" y1="11" x2="14" y2="17" />
  </S>
);

export const IconPlus = (p: P) => (
  <S {...p}>
    <path d="M5 12h14" />
    <path d="M12 5v14" />
  </S>
);

export const IconUser = (p: P) => (
  <S {...p}>
    <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
    <circle cx="12" cy="7" r="4" />
  </S>
);

export const IconClose = (p: P) => (
  <S {...p}>
    <path d="M18 6 6 18" />
    <path d="m6 6 12 12" />
  </S>
);

export const IconBolt = (p: P) => (
  <S {...p}>
    <path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z" />
  </S>
);

export const IconGrid = (p: P) => (
  <S {...p}>
    <rect x="3" y="3" width="7" height="7" rx="1.5" />
    <rect x="14" y="3" width="7" height="7" rx="1.5" />
    <rect x="3" y="14" width="7" height="7" rx="1.5" />
    <rect x="14" y="14" width="7" height="7" rx="1.5" />
  </S>
);

export const IconUpload = (p: P) => (
  <S {...p}>
    <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
    <path d="M17 8l-5-5-5 5" />
    <path d="M12 3v12" />
  </S>
);

export const IconImage = (p: P) => (
  <S {...p}>
    <rect x="3" y="3" width="18" height="18" rx="2" />
    <circle cx="9" cy="9" r="2" />
    <path d="m21 15-4.5-4.5L5 21" />
  </S>
);

// Reveal-in-Finder affordance next to a file path (Lucide external-link).
export const IconExternalLink = (p: P) => (
  <S {...p}>
    <path d="M15 3h6v6" />
    <path d="M10 14 21 3" />
    <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
  </S>
);
