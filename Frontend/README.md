# Vera Frontend

Independent React/Vite client for the Vera API. It can be deployed separately from the backend.

## Local development

1. Copy `.env.example` to `.env.local` and set `VITE_CLERK_PUBLISHABLE_KEY` and `VITE_API_BASE_URL`.
2. Run `npm install`.
3. Run `npm run dev` and open the printed Vite URL (normally `http://localhost:5173`).

The student chat is public. Staff sign-in uses Clerk; staff permissions are checked by the Vera API.

For production, set the same `VITE_*` values in the frontend host's build environment. Set the backend's `FRONTEND_ORIGINS` to the deployed frontend origin.
