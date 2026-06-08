/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // Canvas and surfaces — pure white hierarchy
        canvas:    "#ffffff",
        surface:   "#fafafa",
        raised:    "#ffffff",

        // Borders — ultra-subtle, linear-grade
        edge: {
          DEFAULT: "#e4e4e7",
          strong:  "#d1d5db",
          subtle:  "#f4f4f5",
        },

        // Text — zinc scale
        ink: {
          DEFAULT:   "#18181b",
          secondary: "#52525b",
          tertiary:  "#a1a1aa",
          disabled:  "#d4d4d8",
        },

        // Brand — single accent, used surgically
        brand: {
          DEFAULT: "#e11d48",   // rose-600 — urgency, ops, incidents
          hover:   "#be123c",
          muted:   "#fff1f2",
          border:  "#fecdd3",
          text:    "#9f1239",
        },

        // Severity — semantic only, never decorative
        p1: { bg: "#fef2f2", border: "#fecaca", text: "#b91c1c", dot: "#ef4444" },
        p2: { bg: "#fff7ed", border: "#fed7aa", text: "#c2410c", dot: "#f97316" },
        p3: { bg: "#fefce8", border: "#fef08a", text: "#a16207", dot: "#eab308" },
        p4: { bg: "#f4f4f5", border: "#e4e4e7", text: "#71717a", dot: "#a1a1aa" },

        // Agent states
        agent: {
          pending:  "#a1a1aa",
          running:  "#f97316",
          complete: "#22c55e",
          skipped:  "#d4d4d8",
        },
      },
      fontFamily: {
        sans: ["'Geist'", "Inter", "-apple-system", "BlinkMacSystemFont", "sans-serif"],
        mono: ["'Geist Mono'", "'JetBrains Mono'", "ui-monospace", "monospace"],
      },
      fontSize: {
        "2xs": ["10px", { lineHeight: "14px", letterSpacing: "0.04em" }],
        xs:    ["11px", { lineHeight: "16px" }],
        sm:    ["12px", { lineHeight: "18px" }],
        base:  ["13px", { lineHeight: "20px" }],
        md:    ["14px", { lineHeight: "22px" }],
        lg:    ["15px", { lineHeight: "24px" }],
        xl:    ["16px", { lineHeight: "26px" }],
        "2xl": ["20px", { lineHeight: "28px", letterSpacing: "-0.3px" }],
        "3xl": ["24px", { lineHeight: "32px", letterSpacing: "-0.5px" }],
        "4xl": ["30px", { lineHeight: "38px", letterSpacing: "-0.75px" }],
        "5xl": ["36px", { lineHeight: "44px", letterSpacing: "-1px" }],
      },
      boxShadow: {
        xs:    "0 1px 2px rgba(0,0,0,0.05)",
        sm:    "0 1px 3px rgba(0,0,0,0.06), 0 1px 2px rgba(0,0,0,0.04)",
        card:  "0 1px 3px rgba(0,0,0,0.06), 0 0 0 1px rgba(0,0,0,0.04)",
        focus: "0 0 0 3px rgba(225,29,72,0.15)",
      },
      animation: {
        "fade-in":  "fadeIn 0.15s ease-out",
        "slide-up": "slideUp 0.2s cubic-bezier(0.16,1,0.3,1)",
        "spin-fast":"spin 0.7s linear infinite",
        "pulse-dot":"pulseDot 2s ease-in-out infinite",
      },
      keyframes: {
        fadeIn:   { from:{opacity:"0"}, to:{opacity:"1"} },
        slideUp:  { from:{opacity:"0",transform:"translateY(6px)"}, to:{opacity:"1",transform:"translateY(0)"} },
        pulseDot: { "0%,100%":{opacity:"1",transform:"scale(1)"}, "50%":{opacity:"0.4",transform:"scale(0.75)"} },
      },
    },
  },
  plugins: [],
};
