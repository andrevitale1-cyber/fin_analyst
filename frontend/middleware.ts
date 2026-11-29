import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";
import createMiddleware from 'next-intl/middleware';
import { routing } from './i18n/routing';

const intlMiddleware = createMiddleware(routing);

const isProtectedRoute = createRouteMatcher(['/(en|pt)/dashboard(.*)', '/(en|pt)/profile(.*)']);

export default clerkMiddleware(async (auth, req) => {
  if (req.nextUrl.pathname.startsWith('/api/')) return;
  if (isProtectedRoute(req)) {
    // 1. Pegamos o objeto de autenticação
    const authObject = await auth();

    // 2. Se não tiver ID de usuário (não logado), redireciona manualmente
    if (!authObject.userId) {
      return authObject.redirectToSignIn();
    }
  }
  return intlMiddleware(req);
});

export const config = {
  matcher: [
    '/((?!_next|[^?]*\\.(?:html?|txt|xml|css|js(?!on)|jpe?g|webp|avif|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest|mp4|webm|wasm|riv)).*)',
    '/(api|trpc)(.*)',
  ],
};
