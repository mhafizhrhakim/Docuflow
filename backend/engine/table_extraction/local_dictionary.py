"""Curated offline bilingual vocabulary for DocuFlow OCR correction.

The vocabulary is a conservative source of candidate target words, not an
instruction to rewrite OCR text. It deliberately contains , finance,
procurement, engineering, shipping, and administration terminology commonly
seen in business PDFs. Hunspell remains the general-language spelling layer.

All entries are normalized single alphabetic tokens. Document-specific names,
part numbers, customer names, and values must never be added automatically.
"""
from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from typing import Any

DICTIONARY_VERSION = "2026.11.2-domain-lexicon"

# General business/ vocabulary that is useful across all supported
#  types. Keep terms as single words because the OCR candidate index is
# token-based and must not invent multi-word phrases.
_COMMON_TERMS: dict[str, frozenset[str]] = {
    "en": frozenset("""
        account  accounting accountable accountant accountants
        accrual accruals accrued adjustment adjustments administration
        administrative administrator administrators advisory advice agency
        agreement agreements allocation allowance amount amounts analysis
        annual annually appendix application approval approvals approved
        archive archived archives asset assets assignment attachment
        attachments audit audited auditor auditors authorization authorized
        availability available average balance balances bank banking beneficiary
        beneficiaries benefit benefits bill billing bills branch branches budget
        budgets buyer buyers buying calculation calculations calendar capital
        cash cashflow category categories certificate certificates charge
        charges chart checklist claim claims client clients column columns
        commercial commission commissions commitment commitments communication
        company companies comparison component components compliance compliant
        condition conditions confirmation confirmed contact contacts
        continuation contract contractual contracts control controlled
        controls conversion cost costs country countries credit credits currency
        currencies customer customers data database date dates debit debits
        debt declaration declarations deduction deductions delivery deliveries
        department departments deposit deposits description descriptions detail
        details discrepancy discrepancies  documents domestic draft
        drafts due duration duties duty effective effectiveness email emails
        employee employees employer employers endorsement equipment estimate
        estimated estimates evaluation evidence exchange execution expense
        expenses expiry export exported extension external facility facilities
        factor factors fee fees feedback file files finance financial financing
        fiscal fixed format form forms forwarder frequency function funds
        general goods gross guarantee guarantees handling header headers history
        identifier identification identity import imported improvement index
        information inspection installation instruction instructions insurance
        insured interest interests internal international inventory invoice
        invoices item items journal journals label labels ledger ledgers legal
        liability liabilities license licensed licensing limit limits list lists
        location locations logistics maintenance management manager managers
        manufacturer manufacturers manufacturing margin margins material
        materials maximum minimum misc miscellaneous model models month monthly
        months movement movements name names net notes notice notification
        number numbers obligation obligations office officer officers operation
        operational operations operator operators option options order orders
        original originals overdue owner owners package packages  payment
        payments penalty penalties percentage period periods personnel phone
        policy policies price prices pricing principal procedure procedures
        process processed processing product products production professional
        profile project projects proof property proposal purchase purchaser
         quality quantity quantities quotation quotations rate rates
        ratio receipt receipts received receiver receivers receiving record
        records reference references refund refunds reimbursement reimbursements
        remittance remittances renewal report reports request requested requests
        requirement requirements reserve reserved resources response responses
        responsibility result results return returned revision revisions risk
        risks salary salaries sample samples schedule scheduled schedules
        section sections security service services settlement settlements
        shipment shipments shipping signature signatures source sources
        standard standards statement statements status stock storage subtotal
        subtotals summary summaries supplier suppliers supply supplies support
        surcharge surcharges system systems table tables tax taxable taxes
        technical technique telephone template templates term terms threshold
        time times title titles total totals tracking transaction transactions
        transfer transfers transport transportation type types unit units update
        updated updates upload uploads valid validation value values variation
        vendor vendors version versions volume volumes voucher vouchers warranty
        warranties weight weights withholding workflow work order worksheet
        worksheets year yearly years
    """.split()),
    "id": frozenset("""
        administrasi administratif administrator administratur akomodasi
        akuntan akuntansi akuntabel akumulasi alamat alokasi anggaran anggaran
        angsuran arsip arsipan aset asuransi asuransikan atasan audit auditor
        autentikasi badan bagian barang barangnya basis beban bebas berita
        berkas berkala berkasnya biaya biayanya bilyet bukti bukti pembayaran
        cabang catatan catatannya ceklis daftar dana dananya data debet debit
        deklarasi dekret delegasi departemen deskripsi detail  distribusi
        divisi dokumen dokumentasi draf efektif efektivitas ekspedisi elektronik
        email estimasi evaluasi faktur fasilitas formulir fungsi gabungan
        garansi gedung general gudang hak harian hasil harga harganya honor
        honorarium identifikasi identitas ikhtisar impor indeks industri informasi
        inspeksi instalasi instruksi inventaris inventarisasi investasi
        jadwal jasa jenis jumlah jumlahnya jurnal kalender kantor kapasitas
        karyawan keabsahan kebijakan kebutuhan kegiatan kejelasan kelengkapan
        keamanan keuangan kewajiban kuitansi komisi komunikasi komoditas
        komponen kondisi konfigurasi konfirmasi kontrak kontraktor kontrol
        koordinasi koreksi kredit kualitas kuantitas kuitansi kuitansinya
        lampiran laporan legalitas lembar limit lingkungan lingkup lokasi
        logistik manual manfaat manufaktur margin masa materi material
        maksimum minimum modal model nominal nota notifikasi nomor objek
        operasional operator opsi organisasi otorisasi pajak paket pemasok
        pembayaran pembelian pembiayaan pembukuan pencatatan pencairan
        pendapatan penerimaan pengadaan pengajuan pengakhiran pengalokasian
        pengeluaran pengiriman pengembalian pengesahan pengesanan? pengesahan
        penghitungan pengiriman pengolahan penggunaan pengurusan penagihan
         pencairan penjualan penyedia penyimpanan penyusutan
        peralatan peraturan perbaikan perbandingan perencanaan perusahaan
        perhitungan perjanjian periode persediaan persetujuan pertanggungjawaban
        perubahan permintaan pernyataan persyaratan pesanan petugas pihak
        piutang prosedur proses produk produksi proyek publikasi purchasing
        rancangan rangkuman rasio rekening rekap rekapitulasi referensi
        registrasi regulasi reimburs? revisi risiko riwayat rugi saldo salinan
        sampel satuan sertifikat sistem spesifikasi stok subkontrak subjek
        subsidi suku suku cadang sumber surat susut tabel tagihan tahunan
        tanggal tarif tarifnya tata transaksi transfer transportasi tujuan
        tunjangan tunai tunggakan uraian validasi valuta vendor verifikasi
        versi volume waktu wilayah biaya administrasi
    """.split()),
}

_DOMAIN_TERMS: dict[str, dict[str, frozenset[str]]] = {
    "invoice": {
        "en": frozenset("""
            accountancy     amount billed
            billing billable biller billers chargeback charges creditable
            creditor creditors debit debitnote debtor debtors discount discounted
            discounting disbursement disbursements due  payables payment
            payments payer payee prepayment prepaid postpaid receipt receipted
             receivables recipient remittance remitted remit remittee
            reimbursement reimbursed reimbursing invoice invoiced invoicing
                invoicing itemization itemized
                subtotal subtotals tax taxes
            taxable taxation taxcode taxrate  taxinvoices vat vatable
            withholding withholdingtax deduction deductions discounting
            surcharge surcharges   
            freightcost  deliveryfee latefee penalty penalties
            interest interestdue outstanding overdue overpayment underpayment
            settlement settled balance    
                currency exchange rate
            exchangeable   
               
              creditnote debitnote creditmemo debitmemo
              salesorder salesorders ordernumber
             invoicedate duedate postingdate paymentdate taxperiod
                
             wiretransfer cashpayment cardpayment 
              receiptdate receiptno 
            statement  reconciliation reconciled reconcile
            unbilled billed rebilled rebilling cancelled cancellation correction
            corrected amended amendment adjustment adjusted accrual accrued
            accruals prepayment advance deposit  
               
        """.split()) | frozenset({
            "invoice", "invoices", "receipt", "receipts", "subtotal", "payable",
            "receivable", "remittance", "withholding", "reimbursement",
        }),
        "id": frozenset("""
            faktur faktur pajak fakturasi penagihan tertagih tagihan tagihan
            pembayaran pembayar penerima pembayaran penerimaan kuitansi 
            nota  nomor faktur tanggal faktur tanggal jatuh tempo jatuh
            tempo termin cicilan angsuran pelunasan pelunasan sebagian uang muka
            uang muka pembayaran dimuka pembayaran dimuka pembayaran tunai
            pembayaran transfer pembayaran kartu metode pembayaran status
            pembayaran referensi pembayaran nomor pembayaran nomor kuitansi
            nomor transaksi nilai transaksi nilai tagihan nilai faktur jumlah
            tagihan jumlah pembayaran jumlah pajak pajak pertambahan pajak
            penghasilan pajak masukan pajak keluaran pajak dipotong potongan
            diskon rabat biaya administrasi biaya layanan biaya kirim biaya
            pengiriman biaya penanganan biaya tambahan biaya keterlambatan denda
            bunga piutang utang hutang kredit debit saldo saldo awal saldo akhir
            saldo berjalan saldo terutang sisa pembayaran kurang bayar lebih
            bayar pembayaran berlebih pembayaran kurang rekening bank transfer
            bank virtual account rekening koran mutasi rekening rekonsiliasi
            pencocokan pembukuan akrual akumulasi penyusutan pengakuan pendapatan
            pendapatan diterima dimuka beban dibayar dimuka uang muka deposit
            jaminan pengembalian pengembalian dana pengembalian pembayaran
            penggantian biaya penggantian reimbursement terbilang satuan harga
            harga satuan harga total harga bersih harga kotor nilai bersih nilai
            kotor jumlah bersih jumlah kotor dasar pengenaan pajak dpp ppn pph
            tarif pajak kode pajak faktur keluaran faktur masukan bukti potong
            bukti pembayaran bukti transfer berita acara koreksi faktur revisi
            pembatalan pembetulan penggantian dokumen penagihan surat tagihan
            surat jalan tanggal transaksi tanggal pembayaran tanggal penerimaan
            tanggal penagihan batas pembayaran jatuh tempo sudah dibayar belum
            dibayar belum lunas lunas tertunggak tunggakan pembayaran berkala
            penerima pengirim pelanggan pemasok penjual pembeli
        """.split()),
    },
    "procurement": {
        "en": frozenset("""
            procurement procure procurements procuring purchasing purchaser
             purchase purchases purchased purchasing department
            requisition requisitions requisitioned requisitioner quotation
            quotations quote quotes quoted quotable tender tenders tendering
            bidding bidder bidders bid proposal proposals 
             supplier suppliers vendor vendors 
             sourcing sourceable  
            catalog catalogue catalogues cataloging  itemized
            specification specifications spec technical technicality technicals
              material materials  
            component components assembly assemblies subassembly subassemblies
            spare spares   parts replacement replacements
            consumable consumables equipment equipments machinery machine
            machines instrument instruments tools tooling hardware software
            accessory accessories fitting fittings fixture fixtures fastener
            fasteners bolt bolts nut nuts screw screws washer washers gasket
            gaskets seal seals bearing bearings valve valves pipe pipes piping
            flange flanges coupling couplings hose hoses cable cables wire wires
            connector connectors electrical electronic mechanical hydraulic
            pneumatic insulation insulated lubricant lubrication filter filters
            pump pumps motor motors engine engines compressor compressors
            generator generators sensor sensors switch switches panel panels
            breaker breakers relay relays contactor contactors terminal terminals
            bracket brackets plate plates sheet sheets steel stainless aluminum
            aluminium copper alloy alloys plastic rubber ceramic coating coated
            dimension dimensions diameter length width height thickness weight
            weights measurement measurements tolerance tolerances drawing
            drawings revision revisions model models manufacturer manufacturers
            brand brands origin origins   
             availability stock stockroom warehouse warehousing
            inventory inventories reorder replenishment restock shortage
            shortages surplus surplusage   safety stock
               landedcost freightcost taxcost
             packaging packing package packages pallet pallets crate
            crates carton cartons container containers condition conditions
            quality inspection inspected inspector acceptance rejected rejection
            certificate certificates certification compliance compliant warranty
            warranties guarantee guarantees returnable nonreturnable repair
            maintenance servicing repairable installation commissioning
                
               quantity quantities
        """.split()),
        "id": frozenset("""
            pengadaan pengadaan barang pengadaan jasa pembelian pembelian barang
            pembelian jasa pembelian langsung pembelian tidak langsung pembelian
            rutin pembelian modal pembelian aset permintaan permintaan barang
            permintaan pembelian permintaan  permintaan harga 
             harga  pemasok  vendor tender pelelangan
            lelang pengadaan tender pemasok supplier vendor penyedia penyediaan
            penyedia barang penyedia jasa pemilihan pemasok seleksi pemasok
            pengadaan ulang sumber pemasok sumber barang katalog katalogisasi
            daftar harga daftar barang daftar pemasok penawaran spesifikasi spesifikasi
            teknis lembar data lembar spesifikasi material bahan baku bahan
            mentah bahan habis pakai barang persediaan persediaan stok gudang
            suku cadang suku cadang pengganti komponen rakitan subrakitan
            perakitan peralatan mesin permesinan instrumen perkakas perangkat
            perangkat keras perangkat lunak aksesori aksesoris kelengkapan
            sambungan fitting pengikat baut mur sekrup ring gasket segel seal
            bantalan bearing katup valve pipa perpipaan flensa kopling selang
            kabel kawat konektor koneksi listrik elektronik mekanik hidrolik
            pneumatik isolasi pelumas filter pompa motor mesin kompresor
            generator sensor sakelar panel pemutus relay kontaktor terminal
            braket pelat lembaran baja stainless aluminium tembaga paduan plastik
            karet keramik pelapis dimensi diameter panjang lebar tinggi tebal
            ketebalan berat ukuran pengukuran toleransi gambar teknik gambar
            revisi model merek pabrikan produsen negara asal asal barang waktu
            tunggu waktu pengadaan waktu pengiriman ketersediaan stok persediaan
            pergudangan pengisian ulang kekurangan kelebihan stok minimum stok
            maksimum stok pengaman harga satuan biaya satuan biaya total biaya
            perolehan biaya pengiriman biaya angkut biaya kemasan pengemasan
            pengepakan kemasan palet peti karton kondisi kualitas mutu inspeksi
            pemeriksaan pengujian penguji penerimaan ditolak penolakan sertifikat
            sertifikasi kesesuaian garansi jaminan pengembalian perbaikan
            pemeliharaan perawatan servis pemasangan instalasi komisioning
            kuantitas jumlah satuan ukuran satuan ukur jumlah pesanan jumlah
            minimum jumlah maksimum pesanan pembelian nomor pesanan tanggal
            pesanan pemasok pembeli penjual penerima barang pengiriman barang
            barang diterima barang rusak barang cacat barang kurang barang lebih
            penggantian barang barang pengganti
        """.split()),
    },
    "shipping": {
        "en": frozenset("""
            shipping shipment shipments shipper shippers shipped shipboard
              consignee consignees consignor consignors
            notify notifying   forwarding forwarder
            forwarders freight freightage freighter  
             cargo cargos  container containers
            containerized containerization vessel vessels  voyages port
            ports seaport airport terminal terminals harbor harbour berth berthing
            departure departures arrival arrivals destination destinations origin
            origins transshipment transhipment transit transiting transfer
            transloading loading unloading discharging discharge discharged
                
            customs customhouse declaration declarations clearance cleared
             broker brokerage manifest manifests 
            billings lading ladingbill  waybill waybills 
             billnumber booking bookings  
              
                
               
            sealnumber seal numbers   tracking
               
                
            agent agency carrier carriers transporter transporters transport
            transportation multimodal intermodal transshipment consignments
            consignment consignments pallet pallets package packages parcel
            parcels carton cartons crate crates drums drums bulk breakbulk
            reefer refrigerated temperaturecontrolled hazardous dangerous
             dgcode imo imdg declaration weight grossweight
            netweight tareweight  volume dimension dimensions
            measurement measurements cbm cubicmeter cubicmeters 
            stowage  bay row tier   number eta etd ata
            atd    
               cut off cutoff deadline demurrage
            detention    
               insurance 
            incoterm incoterms exworks fob cif cfr dap dpu ddp fas fca 
              export import exporter importer
               
             pickup  collection 
            warehouse depot distribution distributioncenter lastmile dispatch
            dispatched route routing transload crossdock crossdocking delivery
            delivered  proof   pod
             receivedby shortage damage damaged discrepancy
            exception claim claims return returns returned 
        """.split()),
        "id": frozenset("""
            pengiriman pengangkutan pengapalan pelayaran pelabuhan kapal kargo
            kontainer peti kemas petikemas pengirim penerima pengirim barang
            penerima barang pemilik barang perusahaan pelayaran perusahaan
            pengiriman ekspedisi ekspeditur pengangkut forwarder freight forwarder
            agen pelayaran agen pengiriman agen kargo pengiriman barang muatan
            bongkar muat pemuatan pembongkaran pemindahan transshipment transit
            alih muat pemindahan barang pengiriman antar moda multimoda intermoda
            asal tujuan pelabuhan asal pelabuhan tujuan pelabuhan muat pelabuhan
            bongkar terminal dermaga tambatan sandar keberangkatan kedatangan
            jadwal keberangkatan jadwal kedatangan tanggal keberangkatan tanggal
            kedatangan estimasi kedatangan estimasi keberangkatan tiba berangkat
            tujuan akhir asal barang negara asal negara tujuan pabean bea cukai
            kepabeanan deklarasi pabean dokumen kepabeanan pemeriksaan pabean
            clearance manifes manifest daftar muatan daftar kemasan daftar
            pengepakan packing list daftar barang surat jalan surat pengiriman
            instruksi pengiriman perintah pengiriman bukti pengiriman bukti
            penerimaan tanda terima tanda terima barang bill of lading konosemen
            surat muatan  air waybill nomor kontainer nomor segel segel
            kontainer nomor pelacakan nomor booking konfirmasi booking status
            pengiriman status kontainer pelacakan pelacakan barang pelacakan
            kiriman nomor kiriman nomor resi resi pengiriman pengiriman ekspor
            pengiriman impor eksportir importir pengirim penerima pihak ketiga
            pengiriman langsung pengiriman reguler pengiriman khusus pengantaran
            penjemputan pengambilan pengiriman terakhir distribusi pusat distribusi
            gudang depot penyimpanan penyimpanan sementara penimbunan demurrage
            detention biaya penumpukan biaya penyimpanan biaya pelabuhan biaya
            terminal biaya penanganan biaya angkut ongkos kirim tarif angkutan
            asuransi asuransi laut asuransi kargo nilai pertanggungan nilai barang
            nilai pabean nilai deklarasi berat berat kotor berat bersih berat tara
            berat volume volume kubik dimensi ukuran panjang lebar tinggi jumlah
            koli palet peti karton drum curah muatan curah barang berbahaya
            barang mudah terbakar barang berpendingin rantai dingin suhu muatan
            reefer kontainer reefer kontainer pendingin kontainer kosong kontainer
            penuh stuffing stripping pemuatan pembongkaran jadwal kapal nama kapal
            nomor pelayaran nomor perjalanan estimasi tiba estimasi berangkat
            tanggal muat tanggal bongkar tanggal pengiriman tanggal penerimaan
            tanggal penyerahan batas waktu batas pengiriman tenggat keterlambatan
            kerusakan barang kehilangan barang kekurangan barang kelebihan barang
            barang rusak barang hilang klaim klaim asuransi retur pengembalian
            barang penerimaan barang pemeriksaan kargo pemeriksaan barang
            tanda tangan penerima diterima oleh diserahkan kepada alamat tujuan
            alamat pengirim alamat penerima lokasi pengambilan lokasi pengiriman
            incoterms exworks franco fob cif cfr dap dpu ddp fas fca
        """.split()),
    },
}

_LANGUAGE_ALIASES = {
    "auto": "auto", "both": "auto", "en": "en", "eng": "en",
    "english": "en", "id": "id", "ind": "id", "indonesia": "id",
    "indonesian": "id",
}
_DEFAULT_DOMAINS = ("invoice", "procurement", "shipping")


def _normalize_language(language: str) -> str:
    if not isinstance(language, str):
        raise TypeError("language must be a string")
    normalized = _LANGUAGE_ALIASES.get(language.strip().casefold())
    if normalized is None:
        raise ValueError("language must be one of: auto, en, id")
    return normalized


def _normalize_domains(domains: Iterable[str] | None) -> tuple[str, ...]:
    if domains is None:
        return _DEFAULT_DOMAINS
    if isinstance(domains, str):
        domains = (domains,)
    normalized: list[str] = []
    for domain in domains:
        if not isinstance(domain, str):
            raise TypeError("each dictionary domain must be a string")
        key = domain.strip().casefold()
        if key not in _DOMAIN_TERMS:
            raise ValueError(
                "unsupported dictionary domain; expected invoice, procurement, or shipping"
            )
        if key not in normalized:
            normalized.append(key)
    return tuple(normalized)


def _normalize_terms(terms: Iterable[str]) -> frozenset[str]:
    """Keep only clean single alphabetic tokens consumed by the OCR engine."""
    normalized: set[str] = set()
    for term in terms:
        if not isinstance(term, str):
            continue
        token = term.strip().casefold()
        if len(token) >= 4 and token.isalpha():
            normalized.add(token)
    return frozenset(normalized)


_COMMON_TERMS = {language: _normalize_terms(terms) for language, terms in _COMMON_TERMS.items()}
_DOMAIN_TERMS = {
    domain: {language: _normalize_terms(terms) for language, terms in language_terms.items()}
    for domain, language_terms in _DOMAIN_TERMS.items()
}


@lru_cache(maxsize=24)
def _cached_domain_terms(language: str, domains: tuple[str, ...]) -> tuple[str, ...]:
    """Return terms explicitly associated with the selected domain(s).

    This is ranking evidence, not a separate dictionary or an instruction to
    auto-correct. Keeping it distinct from common terms lets the correction
    engine prefer a domain-relevant spelling over a generic Hunspell neighbor.
    """
    languages = ("en", "id") if language == "auto" else (language,)
    terms: set[str] = set()
    for lang in languages:
        for domain in domains:
            terms.update(_DOMAIN_TERMS[domain][lang])
    return tuple(sorted(terms))


def get_local_dictionary_domain_terms(
    *,
    language: str = "auto",
    domains: Iterable[str] | None = None,
) -> tuple[str, ...]:
    """Return immutable domain-specific words for candidate ranking."""
    selected_language = _normalize_language(language)
    selected_domains = _normalize_domains(domains)
    return _cached_domain_terms(selected_language, selected_domains)


@lru_cache(maxsize=24)
def _cached_base_terms(language: str, domains: tuple[str, ...]) -> tuple[str, ...]:
    languages = ("en", "id") if language == "auto" else (language,)
    terms: set[str] = set()
    for lang in languages:
        terms.update(_COMMON_TERMS[lang])
        for domain in domains:
            terms.update(_DOMAIN_TERMS[domain][lang])
    return tuple(sorted(terms))


def _normalize_additional_terms(terms: Iterable[str] | None) -> set[str]:
    if terms is None:
        return set()
    if isinstance(terms, str):
        terms = (terms,)
    return set(_normalize_terms(terms))


def get_local_dictionary_terms(
    *,
    language: str = "auto",
    domains: Iterable[str] | None = None,
    additional_terms: Iterable[str] | None = None,
) -> tuple[str, ...]:
    """Return sorted curated terms; additional terms remain request-scoped."""
    selected_language = _normalize_language(language)
    selected_domains = _normalize_domains(domains)
    base_terms = _cached_base_terms(selected_language, selected_domains)
    extra_terms = _normalize_additional_terms(additional_terms)
    if not extra_terms:
        return base_terms
    return tuple(sorted(set(base_terms).union(extra_terms)))


def is_local_dictionary_word(
    word: str,
    *,
    language: str = "auto",
    domains: Iterable[str] | None = None,
) -> bool:
    """Check exact membership; never fuzzy-match or mutate the dictionary."""
    if not isinstance(word, str) or not word.strip():
        return False
    return word.strip().casefold() in get_local_dictionary_terms(
        language=language, domains=domains
    )


def get_local_dictionary_metadata() -> dict[str, Any]:
    """Return versioned, non-sensitive lexicon diagnostics."""
    english_count = len(get_local_dictionary_terms(language="en"))
    indonesian_count = len(get_local_dictionary_terms(language="id"))
    return {
        "version": DICTIONARY_VERSION,
        "languages": ["id", "en"],
        "domains": list(_DEFAULT_DOMAINS),
        "term_count": len(get_local_dictionary_terms()),
        "language_term_counts": {"en": english_count, "id": indonesian_count},
        "source": "docuflow_curated_business_domain_lexicon",
        "coverage": "curated_domain_vocabulary_complemented_by_hunspell",
        "third_party_dictionary_payloads_bundled": False,
        "hunspell_dictionary_payloads_installed_by_setup_script": True,
        "first_time_dictionary_setup_network_required": True,
        "runtime_network_required": False,
        "external_network_required": False,
    }


__all__ = [
    "DICTIONARY_VERSION",
    "get_local_dictionary_domain_terms",
    "get_local_dictionary_metadata",
    "get_local_dictionary_terms",
    "is_local_dictionary_word",
]
