import 'axios';

declare module 'axios' {
  interface AxiosRequestConfig {
    skipAuthRefresh?: boolean;
    _retried?: boolean;
    authTokenSent?: string | null;
    authContext?: string;
  }
}
