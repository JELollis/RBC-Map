package org.rbcmap.credentials;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/**
 * Android Keystore-backed storage for RBC Map credentials.
 *
 * A non-exportable AES-256 key lives in AndroidKeyStore. Each value is
 * encrypted with AES-GCM and only the ciphertext is written to the app-private
 * SharedPreferences file. Any Keystore or decryption failure throws; callers
 * must not fall back to plaintext storage.
 */
public final class AndroidCredentialVault {
    private static final String KEYSTORE = "AndroidKeyStore";
    private static final String KEY_ALIAS = "rbc-map-credential-vault";
    private static final String PREFS_NAME = "rbc_map_credentials";
    private static final String TRANSFORMATION = "AES/GCM/NoPadding";
    private static final int GCM_TAG_BITS = 128;
    private static final int IV_LENGTH = 12;

    private AndroidCredentialVault() {
    }

    private static Context appContext() {
        try {
            Class<?> activityClass = Class.forName("org.kivy.android.PythonActivity");
            Object activity = activityClass.getField("mActivity").get(null);
            if (activity instanceof Context) {
                return (Context) activity;
            }
        } catch (Exception ignored) {
            // Fall through to the explicit error below.
        }
        throw new IllegalStateException("Android activity is not available");
    }

    private static SharedPreferences preferences() {
        return appContext().getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    private static SecretKey getOrCreateKey() throws Exception {
        KeyStore keyStore = KeyStore.getInstance(KEYSTORE);
        keyStore.load(null);
        if (keyStore.containsAlias(KEY_ALIAS)) {
            java.security.Key key = keyStore.getKey(KEY_ALIAS, null);
            if (!(key instanceof SecretKey)) {
                throw new IllegalStateException("Keystore entry is not a secret key");
            }
            return (SecretKey) key;
        }
        KeyGenerator generator = KeyGenerator.getInstance(
                KeyProperties.KEY_ALGORITHM_AES, KEYSTORE);
        KeyGenParameterSpec spec = new KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setRandomizedEncryptionRequired(true)
                .build();
        generator.init(spec);
        return generator.generateKey();
    }

    private static String encrypt(String plaintext) throws Exception {
        Cipher cipher = Cipher.getInstance(TRANSFORMATION);
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey());
        byte[] iv = cipher.getIV();
        if (iv == null || iv.length != IV_LENGTH) {
            throw new IllegalStateException("Unexpected GCM IV");
        }
        byte[] ciphertext = cipher.doFinal(
                plaintext.getBytes(StandardCharsets.UTF_8));
        byte[] payload = new byte[1 + IV_LENGTH + ciphertext.length];
        payload[0] = (byte) IV_LENGTH;
        System.arraycopy(iv, 0, payload, 1, IV_LENGTH);
        System.arraycopy(ciphertext, 0, payload, 1 + IV_LENGTH, ciphertext.length);
        return Base64.encodeToString(payload, Base64.NO_WRAP);
    }

    private static String decrypt(String encoded) throws Exception {
        byte[] payload = Base64.decode(encoded, Base64.DEFAULT);
        if (payload.length <= 1) {
            throw new IllegalArgumentException("Stored credential is malformed");
        }
        int ivLength = payload[0] & 0xFF;
        if (ivLength != IV_LENGTH || payload.length <= 1 + ivLength) {
            throw new IllegalArgumentException("Stored credential is malformed");
        }
        byte[] iv = Arrays.copyOfRange(payload, 1, 1 + ivLength);
        byte[] ciphertext = Arrays.copyOfRange(
                payload, 1 + ivLength, payload.length);
        Cipher cipher = Cipher.getInstance(TRANSFORMATION);
        cipher.init(
                Cipher.DECRYPT_MODE,
                getOrCreateKey(),
                new GCMParameterSpec(GCM_TAG_BITS, iv));
        byte[] plaintext = cipher.doFinal(ciphertext);
        return new String(plaintext, StandardCharsets.UTF_8);
    }

    public static void setSecret(String account, String value) throws Exception {
        if (account == null || account.isEmpty()) {
            throw new IllegalArgumentException("Credential account is empty");
        }
        if (value == null || value.isEmpty()) {
            throw new IllegalArgumentException("Refusing to store an empty secret");
        }
        String encrypted = encrypt(value);
        boolean written = preferences()
                .edit()
                .putString(account, encrypted)
                .commit();
        if (!written) {
            throw new IllegalStateException("Could not write credential storage");
        }
    }

    public static String getSecret(String account) throws Exception {
        if (account == null || account.isEmpty()) {
            throw new IllegalArgumentException("Credential account is empty");
        }
        String encrypted = preferences().getString(account, null);
        if (encrypted == null) {
            return null;
        }
        return decrypt(encrypted);
    }

    public static void deleteSecret(String account) throws Exception {
        if (account == null || account.isEmpty()) {
            throw new IllegalArgumentException("Credential account is empty");
        }
        boolean written = preferences().edit().remove(account).commit();
        if (!written) {
            throw new IllegalStateException("Could not update credential storage");
        }
    }
}
