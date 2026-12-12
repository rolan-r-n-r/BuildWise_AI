/**
 * auth-client.ts — Better Auth React client for BuildWise.
 * Handles client-side session management, authentication state hooks, and email OTP.
 */
import { createAuthClient } from 'better-auth/react';
import { emailOTPClient } from 'better-auth/client/plugins';
import { env } from '../config/env';

export const authClient = createAuthClient({
  baseURL: env.VITE_API_URL,
  plugins: [emailOTPClient()],
});

export const {
  signIn,
  signUp,
  signOut,
  useSession,
  getSession,
} = authClient;
