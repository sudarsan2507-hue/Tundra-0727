// True inside the HOSTLINK phone app (its controller screen adds the HostLinkApp bridge).
// There the dashboard drops the side menu and tables: one list of devices, one tap to connect.
export const inApp = typeof window !== "undefined" && !!(window as unknown as { HostLinkApp?: unknown }).HostLinkApp;

/** Laptops and PCs report their system ("Windows 11", "macOS 14"…) where phones report Android. */
export const isComputer = (system?: string | null) => /^(windows|macos|linux)/i.test(system ?? "");
