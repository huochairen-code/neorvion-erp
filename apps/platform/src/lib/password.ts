import type { ApiResponse, AuthPublicKey, EncryptedPasswordPayload } from '@neorvion/shared';
import { authClient } from '@/api/auth-client';
import { unwrapApi } from '@/api/http';

function pemToArrayBuffer(pem: string): ArrayBuffer {
  const body = pem
    .replace('-----BEGIN PUBLIC KEY-----', '')
    .replace('-----END PUBLIC KEY-----', '')
    .replace(/\s/g, '');
  const binary = atob(body);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return bytes.buffer;
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

async function fetchAuthPublicKey(): Promise<AuthPublicKey> {
  return unwrapApi(authClient.get<ApiResponse<AuthPublicKey>>('/api/crypto/public-key'));
}

export async function encryptAuthPassword(plainPassword: string): Promise<EncryptedPasswordPayload> {
  const material = await fetchAuthPublicKey();
  const key = await crypto.subtle.importKey(
    'spki',
    pemToArrayBuffer(material.public_key),
    { name: 'RSA-OAEP', hash: 'SHA-256' },
    false,
    ['encrypt'],
  );
  const cipher = await crypto.subtle.encrypt(
    { name: 'RSA-OAEP' },
    key,
    new TextEncoder().encode(plainPassword),
  );
  return {
    encrypted_password: arrayBufferToBase64(cipher),
    key_id: material.key_id,
    challenge_id: material.challenge_id,
  };
}
