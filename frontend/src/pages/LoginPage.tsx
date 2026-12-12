import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";

import { ApiError } from "../api/client";
import { AuthBrandPanel } from "../components/AuthBrandPanel";
import { ThemeToggle } from "../components/ThemeToggle";
import { useToast } from "../components/ToastProvider";
import { AlertIcon, EyeIcon, EyeOffIcon, LoaderIcon } from "../components/icons";
import { useAuth } from "../hooks/useAuth";
import { getDemoAccountOptions, type DemoAccountOption } from "../lib/demoAuth";
import { cx, focusRing } from "../lib/uiUtils";

const inputClass =
  "block h-12 w-full rounded-xl border border-slate-300 bg-white px-4 text-[15px] text-slate-900 placeholder:text-slate-400 transition-colors hover:border-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-4 focus:ring-indigo-500/15 dark:border-slate-700 dark:bg-slate-950/70 dark:text-slate-100 dark:placeholder:text-slate-500 dark:hover:border-slate-600 dark:focus:border-indigo-400 dark:focus:ring-indigo-400/20";

export function LoginPage() {
  const { isAuthenticated, login } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();
  const location = useLocation();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [activeDemoId, setActiveDemoId] = useState<DemoAccountOption["id"] | null>(null);

  const demoOptions = getDemoAccountOptions();
  const fromPath =
    (location.state as { from?: { pathname?: string } } | null)?.from?.pathname ?? "/chat";

  if (isAuthenticated) {
    return <Navigate to={fromPath} replace />;
  }

  const signInWithCredentials = async (targetEmail: string, targetPassword: string) => {
    setErrorMessage(null);
    setIsSubmitting(true);
    try {
      const signedInUser = await login({ email: targetEmail, password: targetPassword });
      showToast("success", `Welcome back, ${signedInUser.full_name}.`);
      navigate(fromPath, { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Unable to sign in right now. Please try again.");
      }
    } finally {
      setIsSubmitting(false);
      setActiveDemoId(null);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrorMessage(null);

    const trimmedEmail = email.trim().toLowerCase();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setErrorMessage("Please enter a valid email address.");
      return;
    }
    if (!password) {
      setErrorMessage("Please enter your password.");
      return;
    }

    await signInWithCredentials(trimmedEmail, password);
  };

  const handleDemoSignIn = async (option: DemoAccountOption) => {
    setEmail(option.email);
    setPassword(option.password);
    setActiveDemoId(option.id);
    await signInWithCredentials(option.email, option.password);
  };

  return (
    <div className="flex min-h-dvh flex-col bg-slate-50 dark:bg-slate-950 lg:flex-row">
      <AuthBrandPanel />

      <main className="flex flex-1 flex-col items-center justify-center px-4 py-8 sm:px-8 lg:px-12 lg:py-16">
        <div className="mb-4 flex w-full max-w-[480px] justify-end">
          <ThemeToggle />
        </div>
        <div className="w-full max-w-[480px] rounded-2xl border border-slate-200 bg-white p-6 shadow-sm shadow-slate-900/5 dark:border-slate-800 dark:bg-slate-900 dark:shadow-black/40 sm:p-10">
          <div className="mb-8">
            <p className="mb-2 text-xs font-semibold uppercase tracking-[0.18em] text-indigo-600 dark:text-indigo-400 lg:hidden">
              Knowledge Assistant
            </p>
            <h1 className="text-3xl font-semibold tracking-tight text-slate-950 dark:text-white sm:text-4xl">
              Sign in to Knowledge Assistant
            </h1>
            <p className="mt-2.5 text-[15px] leading-6 text-slate-600 dark:text-slate-400">
              Upload documents and ask questions backed by citations.
            </p>
          </div>

          {errorMessage && (
            <div
              role="alert"
              className="mb-6 flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3.5 text-sm leading-5 text-red-800 dark:border-red-900/70 dark:bg-red-950/60 dark:text-red-300"
            >
              <AlertIcon size={18} className="mt-0.5 shrink-0" />
              <span>{errorMessage}</span>
            </div>
          )}

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-5" noValidate>
            <div>
              <label
                htmlFor="login-email"
                className="mb-2 block text-sm font-semibold text-slate-800 dark:text-slate-200"
              >
                Email address
              </label>
              <input
                id="login-email"
                name="email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className={inputClass}
                required
              />
            </div>

            <div>
              <div className="mb-2 flex items-center justify-between gap-4">
                <label
                  htmlFor="login-password"
                  className="block text-sm font-semibold text-slate-800 dark:text-slate-200"
                >
                  Password
                </label>
                <button
                  type="button"
                  onClick={() => setShowPassword((current) => !current)}
                  aria-pressed={showPassword}
                  className={cx(
                    "rounded text-xs font-semibold text-indigo-700 transition-colors hover:text-indigo-900 dark:text-indigo-400 dark:hover:text-indigo-300",
                    focusRing,
                  )}
                >
                  {showPassword ? "Hide password" : "Show password"}
                </button>
              </div>
              <div className="relative">
                <input
                  id="login-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  className={cx(inputClass, "pr-12")}
                  required
                />
                <span className="pointer-events-none absolute right-4 top-1/2 -translate-y-1/2 text-slate-400 dark:text-slate-500">
                  {showPassword ? <EyeIcon size={18} /> : <EyeOffIcon size={18} />}
                </span>
              </div>
            </div>

            <button
              type="submit"
              disabled={isSubmitting}
              className={cx(
                "mt-2 inline-flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-slate-900 px-4 text-[15px] font-semibold text-white shadow-sm transition-colors hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-65 dark:bg-indigo-600 dark:hover:bg-indigo-500",
                focusRing,
              )}
            >
              {isSubmitting ? (
                <>
                  <LoaderIcon size={16} className="animate-spin" />
                  Signing in...
                </>
              ) : (
                "Sign in"
              )}
            </button>
          </form>

          {demoOptions.length > 0 && (
            <section
              aria-label="Quick demo access"
              className="mt-6 rounded-xl border border-slate-200 bg-slate-50/80 p-4 dark:border-slate-800 dark:bg-slate-950/60"
            >
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-300">
                Quick demo access
              </p>
              <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                Sign in with a seeded account configured for this demo environment.
              </p>
              <div
                className={cx(
                  "mt-3 grid gap-2.5",
                  demoOptions.length > 1 ? "grid-cols-1 sm:grid-cols-2" : "grid-cols-1",
                )}
              >
                {demoOptions.map((option) => (
                  <button
                    key={option.id}
                    type="button"
                    disabled={isSubmitting}
                    onClick={() => void handleDemoSignIn(option)}
                    className={cx(
                      "flex flex-col items-start rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-left shadow-sm transition-colors hover:border-indigo-300 hover:bg-indigo-50/40 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:hover:border-indigo-500/60 dark:hover:bg-indigo-950/40",
                      focusRing,
                    )}
                  >
                    <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                      {activeDemoId === option.id ? "Signing in..." : option.label}
                    </span>
                    <span className="text-xs text-slate-500 dark:text-slate-400">
                      {option.roleLabel}
                    </span>
                  </button>
                ))}
              </div>
            </section>
          )}

          <p className="mt-8 text-center text-sm text-slate-600 dark:text-slate-400">
            New here?{" "}
            <Link
              to="/register"
              className={cx(
                "rounded font-semibold text-indigo-700 underline decoration-indigo-300 underline-offset-4 transition-colors hover:text-indigo-900 hover:decoration-indigo-700 dark:text-indigo-400 dark:decoration-indigo-500/60 dark:hover:text-indigo-300",
                focusRing,
              )}
            >
              Create an account
            </Link>
          </p>
        </div>
      </main>
    </div>
  );
}
