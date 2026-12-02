package com.hostlink.client.ui

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import com.hostlink.client.services.HostLinkService

/** Opens Android's system file picker (Storage Access Framework) so the owner chooses what to send. */
class FilePickActivity : Activity() {
    private var transferId: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        transferId = intent.getStringExtra(EXTRA_TRANSFER_ID)
        if (transferId == null || HostLinkService.current == null) { finish(); return }
        val pick = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
        @Suppress("DEPRECATION") startActivityForResult(pick, 1)
    }

    @Deprecated("platform Activity API")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        val id = transferId
        if (id != null) HostLinkService.current?.onFilePicked(id, if (resultCode == RESULT_OK) data?.data else null)
        finish()
    }

    companion object { const val EXTRA_TRANSFER_ID = "transfer_id" }
}
