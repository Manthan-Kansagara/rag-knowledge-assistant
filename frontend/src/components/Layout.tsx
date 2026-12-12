import { useEffect, useId, useRef, useState, type ComponentType, type ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";

import type { UserResponse, UserRole } from "../api/types";
import { useAuth } from "../hooks/useAuth";
import { cx, focusRing } from "../lib/uiUtils";
import { Avatar } from "./Avatar";
import { ThemeToggle } from "./ThemeToggle";
import {
  BookOpenIcon,
  ChevronDownIcon,
  FileTextIcon,
  LogOutIcon,
  MenuIcon,
  MessageIcon,
  XIcon,
} from "./icons";

interface NavItem {
  to: string;
  label: string;
  icon: ComponentType<{ size?: number; className?: string }>;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/chat", label: "Ask Assistant", icon: MessageIcon },
  { to: "/documents", label: "Documents", icon: FileTextIcon },
];

function Brand() {
  return (
    <Link to="/chat" className={cx("flex items-center gap-2.5 rounded-lg py-0.5", focusRing)}>
      <span className="flex size-7 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
        <BookOpenIcon size={16} strokeWidth={2} />
      </span>
      <span className="text-sm font-semibold tracking-tight text-slate-900 dark:text-slate-100">
        Knowledge Assistant
      </span>
    </Link>
  );
}

function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  const headingId = useId();
  return (
    <nav aria-label="Main navigation" className="flex flex-col gap-4">
      <div>
        <h2
          id={headingId}
          className="px-2.5 pb-1.5 text-xs font-medium text-slate-500 dark:text-slate-400"
        >
          Workspace
        </h2>
        <ul aria-labelledby={headingId} className="flex flex-col gap-0.5">
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
            <li key={to}>
              <NavLink
                to={to}
                end
                onClick={onNavigate}
                className={({ isActive }) =>
                  cx(
                    "group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors",
                    isActive
                      ? "bg-gradient-to-r from-sky-100/90 to-indigo-50/75 font-medium text-sky-900 shadow-xs ring-1 ring-sky-200/90 dark:from-indigo-950/80 dark:to-sky-950/50 dark:text-indigo-200 dark:ring-indigo-500/35"
                      : "text-slate-700 hover:bg-sky-50/70 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/80 dark:hover:text-white",
                    focusRing,
                  )
                }
              >
                {({ isActive }) => (
                  <>
                    <Icon
                      size={16}
                      className={cx(
                        isActive
                          ? "text-indigo-600 dark:text-indigo-400"
                          : "text-slate-500 group-hover:text-slate-700 dark:text-slate-400 dark:group-hover:text-slate-200",
                      )}
                    />
                    {label}
                  </>
                )}
              </NavLink>
            </li>
          ))}
        </ul>
      </div>
    </nav>
  );
}

function RoleBadge({ role }: { role: UserRole }) {
  return (
    <span
      className={cx(
        "rounded-md px-1.5 py-0.5 text-[11px] font-medium leading-none ring-1 ring-inset",
        role === "admin"
          ? "bg-indigo-50 text-indigo-700 ring-indigo-200 dark:bg-indigo-950/70 dark:text-indigo-300 dark:ring-indigo-800/80"
          : "bg-slate-100 text-slate-700 ring-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-700",
      )}
    >
      {role === "admin" ? "Admin" : "User"}
    </span>
  );
}

function UserMenu({ user, onSignOut }: { user: UserResponse; onSignOut: () => void }) {
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((v) => !v)}
        className={cx(
          "flex items-center gap-2.5 rounded-lg py-1 pl-1 pr-2 text-left transition-colors hover:bg-slate-100 dark:hover:bg-slate-800",
          focusRing,
        )}
      >
        <Avatar name={user.full_name} size="md" decorative />
        <span className="hidden min-w-0 sm:block">
          <span className="flex items-center gap-2">
            <span className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
              {user.full_name}
            </span>
            <RoleBadge role={user.role} />
          </span>
        </span>
        <span className="sr-only sm:hidden">{user.full_name}, account menu</span>
        <ChevronDownIcon size={14} className="text-slate-500 dark:text-slate-400" />
      </button>

      {open && (
        <div
          id={menuId}
          className="absolute right-0 top-full z-30 mt-2 w-64 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg shadow-slate-900/5 dark:border-slate-800 dark:bg-slate-900 dark:shadow-black/40"
        >
          <div className="flex items-center gap-3 border-b border-slate-100 px-4 py-3 dark:border-slate-800">
            <Avatar name={user.full_name} size="md" decorative />
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <p className="truncate text-sm font-medium text-slate-900 dark:text-slate-100">
                  {user.full_name}
                </p>
                <RoleBadge role={user.role} />
              </div>
              <p className="truncate text-xs text-slate-600 dark:text-slate-400">{user.email}</p>
            </div>
          </div>
          <div className="p-1.5">
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                onSignOut();
              }}
              className={cx(
                "flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-sm text-slate-700 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white",
                focusRing,
              )}
            >
              <LogOutIcon size={16} className="text-slate-500 dark:text-slate-400" />
              Sign out
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function MobileDrawer({
  open,
  onClose,
  children,
}: {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement as HTMLElement | null;
    panelRef.current?.querySelector<HTMLElement>("a, button")?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      previous?.focus();
    };
  }, [open, onClose]);

  return (
    <div
      className={cx("fixed inset-0 z-40 lg:hidden", !open && "pointer-events-none")}
      aria-hidden={!open}
    >
      <div
        className={cx(
          "absolute inset-0 bg-slate-900/30 transition-opacity duration-200 dark:bg-black/60",
          open ? "opacity-100" : "opacity-0",
        )}
        onClick={onClose}
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        inert={!open}
        className={cx(
          "absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col border-r border-slate-200 bg-white/95 shadow-xl backdrop-blur-md transition-transform duration-200 ease-out dark:border-slate-800 dark:bg-slate-900/95",
          open ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex h-14 items-center justify-between border-b border-slate-200 px-4 dark:border-slate-800">
          <span id={titleId}>
            <Brand />
          </span>
          <button
            type="button"
            onClick={onClose}
            className={cx(
              "rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white",
              focusRing,
            )}
          >
            <XIcon size={18} />
            <span className="sr-only">Close navigation</span>
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-3 py-5">{children}</div>
      </div>
    </div>
  );
}

export function Layout({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [drawerOpen, setDrawerOpen] = useState(false);

  const closeDrawer = () => setDrawerOpen(false);

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="min-h-dvh bg-slate-50 bg-[radial-gradient(ellipse_at_top_right,rgba(251,191,36,0.12),transparent_48%),radial-gradient(ellipse_at_top_left,rgba(56,189,248,0.12),transparent_55%)] font-sans text-sm text-slate-900 antialiased dark:bg-slate-950 dark:bg-[radial-gradient(ellipse_at_top_left,rgba(99,102,241,0.18),transparent_55%),radial-gradient(ellipse_at_bottom_right,rgba(14,165,233,0.12),transparent_55%)] dark:text-slate-100">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-white focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:text-indigo-700 focus:shadow-md focus:ring-2 focus:ring-indigo-600 dark:focus:bg-slate-900 dark:focus:text-indigo-300"
      >
        Skip to content
      </a>

      <aside className="fixed inset-y-0 left-0 z-20 hidden w-60 flex-col border-r border-slate-200 bg-white/95 backdrop-blur-md dark:border-slate-800 dark:bg-slate-900/95 lg:flex">
        <div className="flex h-14 items-center border-b border-slate-200 px-5 dark:border-slate-800">
          <Brand />
        </div>
        <div className="flex-1 overflow-y-auto px-3 py-5">
          <SidebarNav />
        </div>
      </aside>

      <MobileDrawer open={drawerOpen} onClose={closeDrawer}>
        <SidebarNav onNavigate={closeDrawer} />
      </MobileDrawer>

      <div className="lg:pl-60">
        <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b border-slate-200 bg-white/85 px-4 backdrop-blur dark:border-slate-800 dark:bg-slate-900/85 sm:px-6 lg:px-8">
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            aria-expanded={drawerOpen}
            className={cx(
              "-ml-1.5 rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white lg:hidden",
              focusRing,
            )}
          >
            <MenuIcon size={20} />
            <span className="sr-only">Open navigation</span>
          </button>
          <div className="lg:hidden">
            <Brand />
          </div>
          <div className="ml-auto flex items-center gap-2.5">
            <ThemeToggle />
            {user && <UserMenu user={user} onSignOut={handleLogout} />}
          </div>
        </header>

        <main
          id="main-content"
          tabIndex={-1}
          className="mx-auto w-full max-w-6xl px-4 py-6 focus:outline-none sm:px-6 sm:py-8 lg:px-8"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
