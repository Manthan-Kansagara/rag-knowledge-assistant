import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";

import { ApiError } from "../api/client";
import { AuthBrandPanel } from "../components/AuthBrandPanel";
import { ThemeToggle } from "../components/ThemeToggle";
import { useToast } from "../components/ToastProvider";
import { AlertIcon, CheckIcon, EyeIcon, EyeOffIcon, LoaderIcon } from "../components/icons";
import { useAuth } from "../hooks/useAuth";
import { cx, focusRing } from "../lib/uiUtils";

const inputClass =
  "block h-12 w-full rounded-xl border border-slate-300 bg-white px-4 text-[15px] text-slate-900 placeholder:text-slate-400 transition-colors hover:border-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-4 focus:ring-indigo-500/15 dark:border-slate-700 dark:bg-slate-950/70 dark:text-slate-100 dark:placeholder:text-slate-500 dark:hover:border-slate-600 dark:focus:border-indigo-400 dark:focus:ring-indigo-400/20";

export function RegisterPage() {
  const { isAuthenticated, register } = useAuth();
  const { showToast } = useToast();
  const navigate = useNavigate();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  if (isAuthenticated) {
    return <Navigate to="/chat" replace />;
  }

  const passwordIsLongEnough = password.length >= 8;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrorMessage(null);

    const trimmedName = fullName.trim();
    const trimmedEmail = email.trim().toLowerCase();

    if (!trimmedName || trimmedName.length > 120) {
      setErrorMessage("Full name must be between 1 and 120 characters.");
      return;
    }
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setErrorMessage("Please enter a valid email address.");
      return;
    }
    if (password.length < 8) {
      setErrorMessage("Password must be at least 8 characters.");
      return;
    }

    setIsSubmitting(true);
    try {
      await register({
        full_name: trimmedName,
        email: trimmedEmail,
        password,
      });
      showToast("success", "Account created. Please sign in.");
      navigate("/login", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Unable to create account right now. Please try again.");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-dvh flex-col bg-slate-50 dark:bg-slate-950 lg:flex-row">
      <AuthBrandPanel compact />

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
              Create your account
            </h1>
            <p className="mt-2.5 text-[15px] leading-6 text-slate-600 dark:text-slate-400">
              Sign up to upload documents and start querying your knowledge base.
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
                htmlFor="register-name"
                className="mb-2 block text-sm font-semibold text-slate-800 dark:text-slate-200"
              >
                Full name
              </label>
              <input
                id="register-name"
                name="full_name"
                type="text"
                autoComplete="name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Your full name"
                className={inputClass}
                required
              />
            </div>

            <div>
              <label
                htmlFor="register-email"
                className="mb-2 block text-sm font-semibold text-slate-800 dark:text-slate-200"
              >
                Email address
              </label>
              <input
                id="register-email"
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
                  htmlFor="register-password"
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
                  id="register-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Choose a password"
                  className={cx(inputClass, "pr-12")}
                  required
                />
                <span className="pointer-events-none absolute right-4 top-1/2 -translate-y-1/2 text-slate-400 dark:text-slate-500">
                  {showPassword ? <EyeIcon size={18} /> : <EyeOffIcon size={18} />}
                </span>
              </div>
              <div
                aria-live="polite"
                className={cx(
                  "mt-2 flex items-center gap-2 text-xs font-medium",
                  passwordIsLongEnough
                    ? "text-emerald-700 dark:text-emerald-400"
                    : "text-slate-500 dark:text-slate-400",
                )}
              >
                {passwordIsLongEnough ? (
                  <CheckIcon size={14} strokeWidth={2.2} />
                ) : (
                  <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
                )}
                <span>At least 8 characters</span>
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
                  Creating account...
                </>
              ) : (
                "Create account"
              )}
            </button>
          </form>

          <p className="mt-8 text-center text-sm text-slate-600 dark:text-slate-400">
            Already have an account?{" "}
            <Link
              to="/login"
              className={cx(
                "rounded font-semibold text-indigo-700 underline decoration-indigo-300 underline-offset-4 transition-colors hover:text-indigo-900 hover:decoration-indigo-700 dark:text-indigo-400 dark:decoration-indigo-500/60 dark:hover:text-indigo-300",
                focusRing,
              )}
            >
              Sign in
            </Link>
          </p>
        </div>
      </main>
    </div>
  );
}
