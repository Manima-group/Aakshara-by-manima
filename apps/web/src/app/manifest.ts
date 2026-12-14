import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Aakshara by Manima",
    short_name: "Aakshara",
    description: "School and college management by Manima",
    start_url: "/app",
    display: "standalone",
    background_color: "#FFFFFF",
    theme_color: "#10234B",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      { src: "/icons/aakshara.svg", sizes: "any", type: "image/svg+xml" },
    ],
  };
}
