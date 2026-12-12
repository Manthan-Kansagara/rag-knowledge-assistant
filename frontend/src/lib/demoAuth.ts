export interface DemoAccountOption {
  id: "user" | "admin";
  label: string;
  roleLabel: string;
  email: string;
  password: string;
}

export function getDemoAccountOptions(
  env: Record<string, string | boolean | undefined> = import.meta.env,
): DemoAccountOption[] {
  if (String(env.VITE_SHOW_DEMO_HELP ?? "").toLowerCase() !== "true") {
    return [];
  }

  const options: DemoAccountOption[] = [];

  const userEmail = String(env.VITE_DEMO_USER_EMAIL ?? "").trim();
  const userPassword = String(env.VITE_DEMO_USER_PASSWORD ?? "");
  if (userEmail && userPassword) {
    options.push({
      id: "user",
      label: "Demo User",
      roleLabel: "Standard User",
      email: userEmail,
      password: userPassword,
    });
  }

  const adminEmail = String(env.VITE_DEMO_ADMIN_EMAIL ?? "").trim();
  const adminPassword = String(env.VITE_DEMO_ADMIN_PASSWORD ?? "");
  if (adminEmail && adminPassword) {
    options.push({
      id: "admin",
      label: "Demo Admin",
      roleLabel: "Administrator",
      email: adminEmail,
      password: adminPassword,
    });
  }

  return options;
}
