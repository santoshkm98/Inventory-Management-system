const PATHS = {
  dash: [<rect key="a" x="3" y="3" width="7" height="9" rx="1.5" />, <rect key="b" x="14" y="3" width="7" height="5" rx="1.5" />, <rect key="c" x="14" y="12" width="7" height="9" rx="1.5" />, <rect key="d" x="3" y="16" width="7" height="5" rx="1.5" />],
  stock: [<path key="a" d="M21 8l-9-5-9 5 9 5 9-5z" />, <path key="b" d="M3 8v8l9 5 9-5V8" />, <path key="c" d="M12 13v8" />],
  req: [<path key="a" d="M4 13l2-8h12l2 8" />, <path key="b" d="M4 13v6h16v-6h-5l-1.5 2h-3L9 13H4z" />],
  order: [<path key="a" d="M9 4h6l1 2h3v14H5V6h3z" />, <path key="b" d="M9 12h6M9 16h4" />],
  batch: [<path key="a" d="M12 3l9 5-9 5-9-5 9-5z" />, <path key="b" d="M3 13l9 5 9-5" />],
  plus: [<path key="a" d="M12 5v14M5 12h14" />],
  bell: [<path key="a" d="M6 16v-5a6 6 0 1 1 12 0v5l1.5 2h-15L6 16z" />, <path key="b" d="M10 21h4" />],
  search: [<circle key="a" cx="11" cy="11" r="6.5" />, <path key="b" d="M20 20l-4.2-4.2" />],
  chevL: [<path key="a" d="M15 6l-6 6 6 6" />],
  chevR: [<path key="a" d="M9 6l6 6-6 6" />],
  chevD: [<path key="a" d="M6 9l6 6 6-6" />],
  up: [<path key="a" d="M12 19V5M6 11l6-6 6 6" />],
  down: [<path key="a" d="M12 5v14M6 13l6 6 6-6" />],
  alert: [<path key="a" d="M12 3l10 18H2L12 3z" />, <path key="b" d="M12 10v5M12 18v.5" />],
  recv: [<path key="a" d="M12 4v12M6 11l6 6 6-6M4 20h16" />],
  issue: [<path key="a" d="M12 20V8M6 13l6-6 6 6M4 4h16" />],
  doc: [<path key="a" d="M6 3h9l4 4v14H6z" />, <path key="b" d="M14 3v5h5M9 13h6M9 17h6" />],
  tick: [<path key="a" d="M5 12.5l4.5 4.5L19 7.5" />],
  sun: [<circle key="a" cx="12" cy="12" r="4" />, <path key="b" d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />],
  moon: [<path key="a" d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z" />],
  x: [<path key="a" d="M6 6l12 12M18 6L6 18" />],
  logout: [<path key="a" d="M9 21H5V3h4M16 7l5 5-5 5M21 12H9" />],
  panel: [<rect key="a" x="3" y="4" width="18" height="16" rx="2" />, <path key="b" d="M9 4v16" />],
  menu: [<path key="a" d="M4 7h16M4 12h16M4 17h16" />],
  supplier: [<path key="a" d="M3 7h11v10H3zM14 11h4l3 3v3h-7" />, <circle key="b" cx="7" cy="18" r="1.6" />, <circle key="c" cx="17.5" cy="18" r="1.6" />],
  common: [<circle key="a" cx="9" cy="12" r="5" />, <circle key="b" cx="15" cy="12" r="5" />],
  chat: [<path key="a" d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1.1-4.6A8 8 0 1 1 21 12z" />],
  refresh: [<path key="a" d="M20 12a8 8 0 1 1-2.4-5.7" />, <path key="b" d="M20 4v5h-5" />],
  forecast: [<path key="a" d="M4 19V5" />, <path key="b" d="M4 19h16" />, <path key="c" d="M8 15l3-4 3 2 5-7" />],
  edit: [<path key="a" d="M4 20h4L19 9l-4-4L4 16v4z" />, <path key="b" d="M13 7l4 4" />],
};

export function Icon({ name, size = 18 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor"
         strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {PATHS[name]}
    </svg>
  );
}
