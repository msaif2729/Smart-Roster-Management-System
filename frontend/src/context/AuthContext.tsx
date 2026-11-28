import React, { createContext, useContext, useState, useEffect } from 'react';
import { apiClient } from '../api/client';

export type UserRole = 'ADMIN' | 'OPERATIONS_MANAGER' | 'POD_LEAD';

export interface AuthUser {
  user_id: number;
  username: string;
  email: string;
  role: UserRole;
  employee_id?: string | null;
  is_active: boolean;
}

interface AuthContextType {
  user: AuthUser | null;
  token: string | null;
  isAuthenticated: boolean;
  isAdmin: boolean;
  canWrite: boolean;
  isReadOnly: boolean;
  login: (username: string, password: string) => Promise<AuthUser>;
  logout: () => void;
  loading: boolean;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [token, setToken] = useState<string | null>(localStorage.getItem('datastraw_jwt'));
  const [loading, setLoading] = useState<boolean>(true);

  // Initialize session from stored JWT
  useEffect(() => {
    let isMounted = true;

    const restoreSession = async () => {
      const savedToken = localStorage.getItem('datastraw_jwt');
      if (savedToken) {
        apiClient.defaults.headers.common['Authorization'] = `Bearer ${savedToken}`;
        try {
          const res = await apiClient.get<AuthUser>('/auth/me');
          if (isMounted) {
            setUser(res.data);
            setToken(savedToken);
          }
        } catch (err: any) {
          console.warn('Session expired or invalid, clearing authentication:', err?.response?.status);
          localStorage.removeItem('datastraw_jwt');
          delete apiClient.defaults.headers.common['Authorization'];
          if (isMounted) {
            setUser(null);
            setToken(null);
          }
        }
      } else {
        if (isMounted) {
          setUser(null);
          setToken(null);
        }
      }
      if (isMounted) {
        setLoading(false);
      }
    };

    restoreSession();

    // Axios 401 interceptor for automatic session expiration handling
    const interceptor = apiClient.interceptors.response.use(
      (response) => response,
      (error) => {
        if (error.response && error.response.status === 401) {
          localStorage.removeItem('datastraw_jwt');
          delete apiClient.defaults.headers.common['Authorization'];
          setUser(null);
          setToken(null);
        }
        return Promise.reject(error);
      }
    );

    return () => {
      isMounted = false;
      apiClient.interceptors.response.eject(interceptor);
    };
  }, []);

  const login = async (username: string, password: string): Promise<AuthUser> => {
    const res = await apiClient.post('/auth/login', { username, password });
    const { access_token, user: loggedUser } = res.data;

    // Persist JWT
    localStorage.setItem('datastraw_jwt', access_token);
    apiClient.defaults.headers.common['Authorization'] = `Bearer ${access_token}`;

    setUser(loggedUser);
    setToken(access_token);
    return loggedUser;
  };

  const logout = () => {
    localStorage.removeItem('datastraw_jwt');
    delete apiClient.defaults.headers.common['Authorization'];
    setUser(null);
    setToken(null);
  };

  const isAuthenticated = !!user && !!token;
  const isAdmin = user?.role === 'ADMIN';
  const canWrite = user?.role === 'ADMIN' || user?.role === 'OPERATIONS_MANAGER';
  const isReadOnly = user?.role === 'POD_LEAD';

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isAuthenticated,
        isAdmin,
        canWrite,
        isReadOnly,
        login,
        logout,
        loading,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
