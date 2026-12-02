package com.hostlink.client.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Stores the device secret encrypted with a non-exportable AES-256-GCM key held in the
 * Android Keystore (hardware-backed where the phone supports it). The ciphertext lives in
 * private SharedPreferences, which are excluded from backups (data_extraction_rules.xml).
 */
class SecureStore(context: Context) {
    private val prefs = context.getSharedPreferences("hostlink_secure", Context.MODE_PRIVATE)

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (ks.getEntry(ALIAS, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    fun putSecret(name: String, value: ByteArray) {
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.ENCRYPT_MODE, key())
        val ct = c.doFinal(value)
        prefs.edit()
            .putString("$name.iv", Base64.encodeToString(c.iv, Base64.NO_WRAP))
            .putString("$name.ct", Base64.encodeToString(ct, Base64.NO_WRAP))
            .apply()
    }

    fun getSecret(name: String): ByteArray? {
        val iv = prefs.getString("$name.iv", null) ?: return null
        val ct = prefs.getString("$name.ct", null) ?: return null
        return try {
            val c = Cipher.getInstance("AES/GCM/NoPadding")
            c.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, Base64.decode(iv, Base64.NO_WRAP)))
            c.doFinal(Base64.decode(ct, Base64.NO_WRAP))
        } catch (e: Exception) {
            Log.e("SecureStore", "cannot decrypt $name", e)
            null
        }
    }

    fun remove(name: String) {
        prefs.edit().remove("$name.iv").remove("$name.ct").apply()
    }

    companion object {
        private const val KEYSTORE = "AndroidKeyStore"
        private const val ALIAS = "hostlink_device_key"
    }
}
