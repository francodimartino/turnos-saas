/**
 * Generado desde contratos/ con openapi-typescript (npm run api:generar). No editar a mano.
 */

export interface paths {
    "/auth/login": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Login */
        post: operations["login_auth_login_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/logout": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Logout */
        post: operations["logout_auth_logout_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/mfa/enrolar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Enrolar Mfa */
        post: operations["enrolar_mfa_auth_mfa_enrolar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/mfa/verificar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Verificar Mfa */
        post: operations["verificar_mfa_auth_mfa_verificar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/refrescar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Refrescar */
        post: operations["refrescar_auth_refrescar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/auth/sesion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Sesion */
        get: operations["sesion_auth_sesion_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/cuenta/contrasena": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cambiar Contrasena */
        post: operations["cambiar_contrasena_cuenta_contrasena_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Health
         * @description 200 solo si el servicio responde y Postgres contesta; 503 sin detalles internos en cualquier otro caso.
         */
        get: operations["health_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/integraciones/calendar-sin-uso": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Integraciones Calendar Sin Uso */
        get: operations["integraciones_calendar_sin_uso_integraciones_calendar_sin_uso_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/notificaciones/problemas": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Problemas Notificaciones */
        get: operations["problemas_notificaciones_notificaciones_problemas_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/plataforma/audit-log/verificar-cadena": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Verificar Cadena Plataforma */
        get: operations["verificar_cadena_plataforma_plataforma_audit_log_verificar_cadena_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Leer Settings */
        get: operations["leer_settings_settings_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/settings/{clave}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Editar Setting */
        put: operations["editar_setting_settings__clave__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Listar */
        get: operations["listar_tenants_get"];
        put?: never;
        /** Alta */
        post: operations["alta_tenants_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ficha */
        get: operations["ficha_tenants__tenant_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/audit-log": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Audit Log */
        get: operations["audit_log_tenants__tenant_id__audit_log_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/audit-log/verificar-cadena": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Verificar Cadena Tenant */
        get: operations["verificar_cadena_tenant_tenants__tenant_id__audit_log_verificar_cadena_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/dar-de-baja": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Dar De Baja */
        post: operations["dar_de_baja_tenants__tenant_id__dar_de_baja_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/facturacion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Leer Facturacion */
        get: operations["leer_facturacion_tenants__tenant_id__facturacion_get"];
        /** Editar Facturacion */
        put: operations["editar_facturacion_tenants__tenant_id__facturacion_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/impersonar/bookings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Bookings */
        post: operations["bookings_tenants__tenant_id__impersonar_bookings_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/impersonar/bookings/{booking_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Booking */
        post: operations["booking_tenants__tenant_id__impersonar_bookings__booking_id__post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/impersonar/clientes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Clientes */
        post: operations["clientes_tenants__tenant_id__impersonar_clientes_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/impersonar/packs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Packs */
        post: operations["packs_tenants__tenant_id__impersonar_packs_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/impersonar/profesionales": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Profesionales */
        post: operations["profesionales_tenants__tenant_id__impersonar_profesionales_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/impersonar/servicios": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Servicios */
        post: operations["servicios_tenants__tenant_id__impersonar_servicios_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/integraciones/{tipo}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Cargar Integracion */
        put: operations["cargar_integracion_tenants__tenant_id__integraciones__tipo__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/levantar-suspension": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Levantar Suspension */
        post: operations["levantar_suspension_tenants__tenant_id__levantar_suspension_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/limpiezas-calendar/descartar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Descartar Limpieza */
        post: operations["descartar_limpieza_tenants__tenant_id__limpiezas_calendar_descartar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/owner/reset-totp": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reset Totp Owner */
        post: operations["reset_totp_owner_tenants__tenant_id__owner_reset_totp_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/owners": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Owners */
        get: operations["owners_tenants__tenant_id__owners_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/reactivar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reactivar */
        post: operations["reactivar_tenants__tenant_id__reactivar_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/reenviar-invitacion": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reenviar */
        post: operations["reenviar_tenants__tenant_id__reenviar_invitacion_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/slug": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Cambiar Slug */
        post: operations["cambiar_slug_tenants__tenant_id__slug_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/tenants/{tenant_id}/suspender": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Suspender */
        post: operations["suspender_tenants__tenant_id__suspender_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** AltaTenantIn */
        AltaTenantIn: {
            /** Name */
            name: string;
            /** Owner Email */
            owner_email: string;
            /** Owner Nombre */
            owner_nombre?: unknown;
            /** Settings */
            settings?: {
                [key: string]: unknown;
            } | null;
            /** Slug */
            slug: string;
        };
        /** BookingDetalleOut */
        BookingDetalleOut: {
            /** Booking Pack Id */
            booking_pack_id: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Customer Name */
            customer_name: string | null;
            /** Customer Phone */
            customer_phone: string | null;
            /** Deposit Status */
            deposit_status: string;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Google Calendar Event Id */
            google_calendar_event_id: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Pending Expires At */
            pending_expires_at: string | null;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /** Professional Name */
            professional_name: string;
            /** Service Duration Minutes */
            service_duration_minutes: number;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Service Name */
            service_name: string;
            /** Service Price */
            service_price: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            /** Status */
            status: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** BookingResumenOut */
        BookingResumenOut: {
            /** Booking Pack Id */
            booking_pack_id: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Customer Name */
            customer_name: string | null;
            /** Deposit Status */
            deposit_status: string;
            /**
             * End At
             * Format: date-time
             */
            end_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Pending Expires At */
            pending_expires_at: string | null;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /** Professional Name */
            professional_name: string;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /** Service Name */
            service_name: string;
            /**
             * Start At
             * Format: date-time
             */
            start_at: string;
            /** Status */
            status: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** CadenaAuditOut */
        CadenaAuditOut: {
            /** Fila Invalida Chain Seq */
            fila_invalida_chain_seq: number | null;
            /** Fila Invalida Id */
            fila_invalida_id: string | null;
            /** Integra */
            integra: boolean;
            /** Tenant Id */
            tenant_id: string | null;
        };
        /** CambiarContrasenaIn */
        CambiarContrasenaIn: {
            /** Contrasena Actual */
            contrasena_actual: string;
            /** Contrasena Nueva */
            contrasena_nueva: string;
        };
        /** CambiarContrasenaOut */
        CambiarContrasenaOut: {
            /** Otras Sesiones Cerradas */
            otras_sesiones_cerradas: boolean;
        };
        /** CambioSlugIn */
        CambioSlugIn: {
            /** Slug */
            slug: unknown;
        };
        /** CambioSlugOut */
        CambioSlugOut: {
            /** Slug Anterior */
            slug_anterior: string;
            /** Slug Nuevo */
            slug_nuevo: string;
            /** Tenant Id */
            tenant_id: string;
        };
        /** ClienteOut */
        ClienteOut: {
            /** Channel */
            channel: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Deleted At */
            deleted_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Name */
            name: string | null;
            /** Phone */
            phone: string | null;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** DescarteLimpiezaIn */
        DescarteLimpiezaIn: {
            /** Event Id */
            event_id?: unknown;
            /** Integration Id */
            integration_id?: unknown;
            /** Motivo */
            motivo?: unknown;
        };
        /** DescarteLimpiezaOut */
        DescarteLimpiezaOut: {
            /** Estado */
            estado: string;
            /** Event Id */
            event_id: string;
            /** Tenant Id */
            tenant_id: string;
        };
        /** DetalleErrorOut */
        DetalleErrorOut: {
            /** Codigo */
            codigo: string;
            /** Mensaje */
            mensaje: string;
        };
        /** EnrolarMFAOut */
        EnrolarMFAOut: {
            /** Factor Id */
            factor_id: string;
            /** Qr Code */
            qr_code: string;
            /** Secret */
            secret: string;
            /** Uri */
            uri: string;
        };
        /** EntradaAudit */
        EntradaAudit: {
            /** Action */
            action: string;
            /** Actor Id */
            actor_id: string | null;
            /** Actor Type */
            actor_type: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Entity */
            entity: string | null;
            /** Entity Id */
            entity_id: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Metadata */
            metadata: {
                [key: string]: unknown;
            } | null;
            /** Tenant Id */
            tenant_id: string | null;
        };
        /** ErrorOut */
        ErrorOut: {
            detail: components["schemas"]["DetalleErrorOut"];
        };
        /** Facturacion */
        Facturacion: {
            /** Billing Notes */
            billing_notes: string | null;
            /** Paid Until */
            paid_until: string | null;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** FacturacionIn */
        FacturacionIn: {
            /** Billing Notes */
            billing_notes?: string | null;
            /** Paid Until */
            paid_until?: string | null;
        };
        /** IntegracionIn */
        IntegracionIn: {
            /** Config */
            config?: unknown;
            /** Secret */
            secret?: unknown;
        };
        /** IntegracionSinUsoOut */
        IntegracionSinUsoOut: {
            /** Dias Sin Uso */
            dias_sin_uso: number;
            /**
             * Integration Id
             * Format: uuid
             */
            integration_id: string;
            /**
             * Professional Id
             * Format: uuid
             */
            professional_id: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            /**
             * Ultimo Uso
             * Format: date-time
             */
            ultimo_uso: string;
        };
        /** InvitacionOut */
        InvitacionOut: {
            /**
             * Cuenta Existente
             * @default false
             */
            cuenta_existente: boolean;
            /** Estado Invitacion */
            estado_invitacion: string;
            /** Tenant Id */
            tenant_id: string;
        };
        /** LoginIn */
        LoginIn: {
            /** Email */
            email: string;
            /** Password */
            password: string;
            /** Tenant User Id */
            tenant_user_id?: string | null;
            /** Turnstile Token */
            turnstile_token?: string | null;
        };
        /** MFAVerificadaOut */
        MFAVerificadaOut: {
            /** Expira En */
            expira_en: number;
            /**
             * Siguiente Paso
             * @constant
             */
            siguiente_paso: "listo";
        };
        /** NotificacionConProblema */
        NotificacionConProblema: {
            /** Channel */
            channel: string;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Last Error */
            last_error: string | null;
            /** Retry Count */
            retry_count: number;
            /** Sent At */
            sent_at: string | null;
            /** Status */
            status: string;
            /** Template */
            template: string | null;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** OwnerOut */
        OwnerOut: {
            /** Email */
            email: string | null;
            /** Nombre */
            nombre: string | null;
            /** Tiene Cuenta */
            tiene_cuenta: boolean;
            /** Usuario Id */
            usuario_id: string;
        };
        /** PackOut */
        PackOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * End Customer Id
             * Format: uuid
             */
            end_customer_id: string;
            /** Expires At */
            expires_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Origin */
            origin: string;
            /** Payment Status */
            payment_status: string;
            /**
             * Service Id
             * Format: uuid
             */
            service_id: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            /** Total Sessions */
            total_sessions: number;
            /** Used Sessions */
            used_sessions: number;
        };
        /** ProblemasNotificaciones */
        ProblemasNotificaciones: {
            /** Limpiezas Calendar */
            limpiezas_calendar: components["schemas"]["EntradaAudit"][];
            /** Notificaciones */
            notificaciones: components["schemas"]["NotificacionConProblema"][];
        };
        /** ProfesionalOut */
        ProfesionalOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Active */
            is_active: boolean;
            /** Name */
            name: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            /** Tenant User Id */
            tenant_user_id: string | null;
        };
        /** ReenviarInvitacionIn */
        ReenviarInvitacionIn: {
            /** Owner Email */
            owner_email?: string | null;
            /** Owner Nombre */
            owner_nombre?: unknown;
        };
        /** RefrescoOut */
        RefrescoOut: {
            /** Expira En */
            expira_en: number;
        };
        /** ResetTotpIn */
        ResetTotpIn: {
            /** Motivo */
            motivo?: unknown;
            /** Usuario Id */
            usuario_id?: string | null;
        };
        /** ResetTotpOut */
        ResetTotpOut: {
            /** Factores Eliminados */
            factores_eliminados: number;
            /** Otros Negocios */
            otros_negocios: number;
            /** Sesiones Cerradas */
            sesiones_cerradas: number;
            /** Tenant Id */
            tenant_id: string;
            /** Usuario Id */
            usuario_id: string;
        };
        /** ResultadoIntegracion */
        ResultadoIntegracion: {
            /**
             * Integration Id
             * Format: uuid
             */
            integration_id: string;
            /** Integration Type */
            integration_type: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
            /** Webhook Key */
            webhook_key: string;
        };
        /** SaludOut */
        SaludOut: {
            /** Commit */
            commit: string;
            /** Estado */
            estado: string;
        };
        /** ServicioOut */
        ServicioOut: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Deposit Amount */
            deposit_amount: string | null;
            /** Duration Minutes */
            duration_minutes: number;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Is Active */
            is_active: boolean;
            /** Name */
            name: string;
            /** Price */
            price: string;
            /**
             * Tenant Id
             * Format: uuid
             */
            tenant_id: string;
        };
        /** SesionOut */
        SesionOut: {
            /** Aal */
            aal: string;
            /** Factor Mfa Id */
            factor_mfa_id?: string | null;
            /** Is Owner */
            is_owner?: boolean | null;
            /** Permisos */
            permisos?: string[] | null;
            /** Tenant Id */
            tenant_id?: string | null;
            /** User Id */
            user_id: string;
        };
        /** SettingEditadoOut */
        SettingEditadoOut: {
            desde: components["schemas"]["ValorJson"];
            hasta: components["schemas"]["ValorJson"];
            /** Key */
            key: string;
        };
        /** SettingIn */
        SettingIn: {
            /**
             * Confirmar Reduccion
             * @default false
             */
            confirmar_reduccion: boolean;
            /** Valor */
            valor: unknown;
        };
        /** SettingsPlataformaOut */
        SettingsPlataformaOut: {
            [key: string]: components["schemas"]["ValorJson"];
        };
        /** SiguientePasoOut */
        SiguientePasoOut: {
            /** Expira En */
            expira_en: number;
            /** Factor Id */
            factor_id?: string | null;
            /**
             * Siguiente Paso
             * @enum {string}
             */
            siguiente_paso: "verificar_mfa" | "enrolar_mfa" | "listo";
        };
        /** TenantAdmin */
        TenantAdmin: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Deactivated At */
            deactivated_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            id: string;
            /** Invitacion Pendiente */
            invitacion_pendiente: boolean;
            /** Name */
            name: string;
            /** Owner Email */
            owner_email: string | null;
            /** Owner Nombre */
            owner_nombre: string | null;
            /** Paid Until */
            paid_until: string | null;
            /** Plan */
            plan: string;
            /** Slug */
            slug: string;
            /** Status */
            status: string;
        };
        ValorJson: unknown;
        /** VerificarMFAIn */
        VerificarMFAIn: {
            /** Codigo */
            codigo: string;
            /**
             * Factor Id
             * Format: uuid
             */
            factor_id: string;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    login_auth_login_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LoginIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SiguientePasoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    logout_auth_logout_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    enrolar_mfa_auth_mfa_enrolar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EnrolarMFAOut"];
                };
            };
        };
    };
    verificar_mfa_auth_mfa_verificar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["VerificarMFAIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["MFAVerificadaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    refrescar_auth_refrescar_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RefrescoOut"];
                };
            };
        };
    };
    sesion_auth_sesion_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SesionOut"];
                };
            };
        };
    };
    cambiar_contrasena_cuenta_contrasena_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CambiarContrasenaIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CambiarContrasenaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    health_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SaludOut"];
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SaludOut"];
                };
            };
        };
    };
    integraciones_calendar_sin_uso_integraciones_calendar_sin_uso_get: {
        parameters: {
            query?: {
                dias?: string | null;
                limit?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["IntegracionSinUsoOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    problemas_notificaciones_notificaciones_problemas_get: {
        parameters: {
            query?: {
                limit?: number;
                canal?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemasNotificaciones"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    verificar_cadena_plataforma_plataforma_audit_log_verificar_cadena_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CadenaAuditOut"];
                };
            };
        };
    };
    leer_settings_settings_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SettingsPlataformaOut"];
                };
            };
        };
    };
    editar_setting_settings__clave__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                clave: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SettingIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SettingEditadoOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    listar_tenants_get: {
        parameters: {
            query?: {
                status?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantAdmin"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    alta_tenants_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AltaTenantIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvitacionOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    ficha_tenants__tenant_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TenantAdmin"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    audit_log_tenants__tenant_id__audit_log_get: {
        parameters: {
            query?: {
                action?: string | null;
                actor_type?: string | null;
                desde?: string | null;
                hasta?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["EntradaAudit"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    verificar_cadena_tenant_tenants__tenant_id__audit_log_verificar_cadena_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CadenaAuditOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    dar_de_baja_tenants__tenant_id__dar_de_baja_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    leer_facturacion_tenants__tenant_id__facturacion_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Facturacion"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    editar_facturacion_tenants__tenant_id__facturacion_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FacturacionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Facturacion"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    bookings_tenants__tenant_id__impersonar_bookings_post: {
        parameters: {
            query: {
                desde: string;
                hasta: string;
                estados?: string[] | null;
                professional_id?: string | null;
                limite?: number;
                offset?: number;
                motivo?: string | null;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BookingResumenOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    booking_tenants__tenant_id__impersonar_bookings__booking_id__post: {
        parameters: {
            query?: {
                motivo?: string | null;
            };
            header?: never;
            path: {
                tenant_id: string;
                booking_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BookingDetalleOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    clientes_tenants__tenant_id__impersonar_clientes_post: {
        parameters: {
            query?: {
                busqueda?: string | null;
                limite?: number;
                offset?: number;
                motivo?: string | null;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ClienteOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    packs_tenants__tenant_id__impersonar_packs_post: {
        parameters: {
            query?: {
                end_customer_id?: string | null;
                limite?: number;
                offset?: number;
                motivo?: string | null;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PackOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    profesionales_tenants__tenant_id__impersonar_profesionales_post: {
        parameters: {
            query?: {
                incluir_inactivos?: boolean;
                limite?: number;
                offset?: number;
                motivo?: string | null;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfesionalOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    servicios_tenants__tenant_id__impersonar_servicios_post: {
        parameters: {
            query?: {
                incluir_inactivos?: boolean;
                limite?: number;
                offset?: number;
                motivo?: string | null;
            };
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ServicioOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cargar_integracion_tenants__tenant_id__integraciones__tipo__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
                tipo: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["IntegracionIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResultadoIntegracion"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    levantar_suspension_tenants__tenant_id__levantar_suspension_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    descartar_limpieza_tenants__tenant_id__limpiezas_calendar_descartar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DescarteLimpiezaIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DescarteLimpiezaOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    reset_totp_owner_tenants__tenant_id__owner_reset_totp_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ResetTotpIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResetTotpOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    owners_tenants__tenant_id__owners_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OwnerOut"][];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    reactivar_tenants__tenant_id__reactivar_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    reenviar_tenants__tenant_id__reenviar_invitacion_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ReenviarInvitacionIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvitacionOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    cambiar_slug_tenants__tenant_id__slug_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CambioSlugIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CambioSlugOut"];
                };
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
    suspender_tenants__tenant_id__suspender_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                tenant_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Un parámetro o el cuerpo del pedido no es válido; el cuerpo no repite lo recibido. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorOut"];
                };
            };
        };
    };
}
