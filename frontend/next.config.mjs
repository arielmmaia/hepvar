/** @type {import('next').NextConfig} */
const nextConfig = {
  // Strict Mode mounts effects twice in development, which would open every event stream twice.
  reactStrictMode: false,
};
export default nextConfig;
