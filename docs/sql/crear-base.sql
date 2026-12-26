-- ProcesamientoDeDatos: crea o actualiza la base. Se puede ejecutar más de una vez.
-- Ejecútelo sobre la base ya creada: CREATE DATABASE ProcesamientoDeDatos;
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

IF OBJECT_ID(N'[__EFMigrationsHistory]') IS NULL
BEGIN
    CREATE TABLE [__EFMigrationsHistory] (
        [MigrationId] nvarchar(150) NOT NULL,
        [ProductVersion] nvarchar(32) NOT NULL,
        CONSTRAINT [PK___EFMigrationsHistory] PRIMARY KEY ([MigrationId])
    );
END;
GO

BEGIN TRANSACTION;
IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [AuditEvent] (
        [Id] bigint NOT NULL IDENTITY,
        [At] datetimeoffset NOT NULL,
        [UserName] nvarchar(80) NOT NULL,
        [Action] nvarchar(500) NOT NULL,
        CONSTRAINT [PK_AuditEvent] PRIMARY KEY ([Id])
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [Client] (
        [Id] nvarchar(16) NOT NULL,
        [Name] nvarchar(80) NOT NULL,
        CONSTRAINT [PK_Client] PRIMARY KEY ([Id])
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [RuleSetVersion] (
        [Version] int NOT NULL,
        [RulesJson] nvarchar(max) NOT NULL,
        [CreatedAt] datetimeoffset NOT NULL,
        CONSTRAINT [PK_RuleSetVersion] PRIMARY KEY ([Version])
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [RuleSetting] (
        [Key] nvarchar(30) NOT NULL,
        [Value] nvarchar(300) NOT NULL,
        [Status] nvarchar(20) NOT NULL,
        [ConfirmedBy] nvarchar(80) NULL,
        [ConfirmedAt] datetimeoffset NULL,
        CONSTRAINT [PK_RuleSetting] PRIMARY KEY ([Key])
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [AspNetUsers] (
        [Id] nvarchar(450) NOT NULL,
        [FullName] nvarchar(80) NOT NULL,
        [Role] nvarchar(20) NOT NULL,
        [ClientId] nvarchar(16) NULL,
        [Active] bit NOT NULL,
        [MustChangePassword] bit NOT NULL,
        [LastLogin] datetimeoffset NULL,
        [UserName] nvarchar(256) NULL,
        [NormalizedUserName] nvarchar(256) NULL,
        [Email] nvarchar(256) NULL,
        [NormalizedEmail] nvarchar(256) NULL,
        [EmailConfirmed] bit NOT NULL,
        [PasswordHash] nvarchar(max) NULL,
        [SecurityStamp] nvarchar(max) NULL,
        [ConcurrencyStamp] nvarchar(max) NULL,
        [PhoneNumber] nvarchar(max) NULL,
        [PhoneNumberConfirmed] bit NOT NULL,
        [TwoFactorEnabled] bit NOT NULL,
        [LockoutEnd] datetimeoffset NULL,
        [LockoutEnabled] bit NOT NULL,
        [AccessFailedCount] int NOT NULL,
        CONSTRAINT [PK_AspNetUsers] PRIMARY KEY ([Id]),
        CONSTRAINT [FK_AspNetUsers_Client_ClientId] FOREIGN KEY ([ClientId]) REFERENCES [Client] ([Id]) ON DELETE NO ACTION
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [Study] (
        [Id] nvarchar(16) NOT NULL,
        [ClientId] nvarchar(16) NOT NULL,
        [Name] nvarchar(80) NOT NULL,
        [Module] nvarchar(3) NOT NULL,
        [Source] nvarchar(10) NOT NULL,
        [DatasetKey] nvarchar(40) NULL,
        [StateJson] nvarchar(max) NOT NULL,
        [CreatedAt] datetimeoffset NOT NULL,
        [RowVersion] rowversion NOT NULL,
        CONSTRAINT [PK_Study] PRIMARY KEY ([Id]),
        CONSTRAINT [FK_Study_Client_ClientId] FOREIGN KEY ([ClientId]) REFERENCES [Client] ([Id]) ON DELETE NO ACTION
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [AspNetUserClaims] (
        [Id] int NOT NULL IDENTITY,
        [UserId] nvarchar(450) NOT NULL,
        [ClaimType] nvarchar(max) NULL,
        [ClaimValue] nvarchar(max) NULL,
        CONSTRAINT [PK_AspNetUserClaims] PRIMARY KEY ([Id]),
        CONSTRAINT [FK_AspNetUserClaims_AspNetUsers_UserId] FOREIGN KEY ([UserId]) REFERENCES [AspNetUsers] ([Id]) ON DELETE CASCADE
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [AspNetUserLogins] (
        [LoginProvider] nvarchar(450) NOT NULL,
        [ProviderKey] nvarchar(450) NOT NULL,
        [ProviderDisplayName] nvarchar(max) NULL,
        [UserId] nvarchar(450) NOT NULL,
        CONSTRAINT [PK_AspNetUserLogins] PRIMARY KEY ([LoginProvider], [ProviderKey]),
        CONSTRAINT [FK_AspNetUserLogins_AspNetUsers_UserId] FOREIGN KEY ([UserId]) REFERENCES [AspNetUsers] ([Id]) ON DELETE CASCADE
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [AspNetUserTokens] (
        [UserId] nvarchar(450) NOT NULL,
        [LoginProvider] nvarchar(450) NOT NULL,
        [Name] nvarchar(450) NOT NULL,
        [Value] nvarchar(max) NULL,
        CONSTRAINT [PK_AspNetUserTokens] PRIMARY KEY ([UserId], [LoginProvider], [Name]),
        CONSTRAINT [FK_AspNetUserTokens_AspNetUsers_UserId] FOREIGN KEY ([UserId]) REFERENCES [AspNetUsers] ([Id]) ON DELETE CASCADE
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [Publication] (
        [Id] nvarchar(16) NOT NULL,
        [ClientId] nvarchar(16) NOT NULL,
        [StudyId] nvarchar(16) NOT NULL,
        [Period] nvarchar(6) NOT NULL,
        [PublishedAt] datetimeoffset NOT NULL,
        [PublishedBy] nvarchar(80) NOT NULL,
        [Verbatims] bit NOT NULL,
        [LinkHours] float NOT NULL,
        [SnapshotJson] nvarchar(max) NOT NULL,
        [QuotesJson] nvarchar(max) NOT NULL,
        [FilesJson] nvarchar(max) NOT NULL,
        [WithdrawnAt] datetimeoffset NULL,
        CONSTRAINT [PK_Publication] PRIMARY KEY ([Id]),
        CONSTRAINT [FK_Publication_Study_StudyId] FOREIGN KEY ([StudyId]) REFERENCES [Study] ([Id]) ON DELETE NO ACTION
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [ResultArtifact] (
        [Id] nvarchar(16) NOT NULL,
        [ClientId] nvarchar(16) NOT NULL,
        [StudyId] nvarchar(16) NOT NULL,
        [Period] nvarchar(6) NOT NULL,
        [Kind] nvarchar(30) NOT NULL,
        [FileName] nvarchar(80) NOT NULL,
        [MediaType] nvarchar(120) NOT NULL,
        [Size] bigint NOT NULL,
        [Sha256] nvarchar(64) NOT NULL,
        [RunKey] nvarchar(64) NOT NULL,
        [CreatedAt] datetimeoffset NOT NULL,
        CONSTRAINT [PK_ResultArtifact] PRIMARY KEY ([Id]),
        CONSTRAINT [FK_ResultArtifact_Study_StudyId] FOREIGN KEY ([StudyId]) REFERENCES [Study] ([Id]) ON DELETE NO ACTION
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [SourceFile] (
        [Id] nvarchar(16) NOT NULL,
        [ClientId] nvarchar(16) NOT NULL,
        [StudyId] nvarchar(16) NOT NULL,
        [Period] nvarchar(6) NOT NULL,
        [FileName] nvarchar(260) NOT NULL,
        [Size] bigint NOT NULL,
        [Sha256] nvarchar(64) NOT NULL,
        [UploadedAt] datetimeoffset NOT NULL,
        [UploadedBy] nvarchar(80) NOT NULL,
        CONSTRAINT [PK_SourceFile] PRIMARY KEY ([Id]),
        CONSTRAINT [FK_SourceFile_Study_StudyId] FOREIGN KEY ([StudyId]) REFERENCES [Study] ([Id]) ON DELETE NO ACTION
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [UserStudyAccess] (
        [UserId] nvarchar(450) NOT NULL,
        [StudyId] nvarchar(16) NOT NULL,
        [ClientId] nvarchar(16) NOT NULL,
        CONSTRAINT [PK_UserStudyAccess] PRIMARY KEY ([UserId], [StudyId]),
        CONSTRAINT [FK_UserStudyAccess_AspNetUsers_UserId] FOREIGN KEY ([UserId]) REFERENCES [AspNetUsers] ([Id]) ON DELETE CASCADE,
        CONSTRAINT [FK_UserStudyAccess_Study_StudyId] FOREIGN KEY ([StudyId]) REFERENCES [Study] ([Id]) ON DELETE CASCADE
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [DownloadLink] (
        [TokenHash] nvarchar(64) NOT NULL,
        [ClientId] nvarchar(16) NOT NULL,
        [PublicationId] nvarchar(16) NOT NULL,
        [Kind] nvarchar(30) NOT NULL,
        [UserId] nvarchar(450) NOT NULL,
        [ExpiresAt] datetimeoffset NOT NULL,
        CONSTRAINT [PK_DownloadLink] PRIMARY KEY ([TokenHash]),
        CONSTRAINT [FK_DownloadLink_Publication_PublicationId] FOREIGN KEY ([PublicationId]) REFERENCES [Publication] ([Id]) ON DELETE CASCADE
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE TABLE [Wave] (
        [StudyId] nvarchar(16) NOT NULL,
        [Period] nvarchar(6) NOT NULL,
        [ClientId] nvarchar(16) NOT NULL,
        [SourceFileId] nvarchar(16) NOT NULL,
        [Cases] int NOT NULL,
        [EffectiveBase] float NOT NULL,
        CONSTRAINT [PK_Wave] PRIMARY KEY ([StudyId], [Period]),
        CONSTRAINT [FK_Wave_SourceFile_SourceFileId] FOREIGN KEY ([SourceFileId]) REFERENCES [SourceFile] ([Id]) ON DELETE NO ACTION,
        CONSTRAINT [FK_Wave_Study_StudyId] FOREIGN KEY ([StudyId]) REFERENCES [Study] ([Id]) ON DELETE NO ACTION
    );
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_AspNetUserClaims_UserId] ON [AspNetUserClaims] ([UserId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_AspNetUserLogins_UserId] ON [AspNetUserLogins] ([UserId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [EmailIndex] ON [AspNetUsers] ([NormalizedEmail]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_AspNetUsers_ClientId] ON [AspNetUsers] ([ClientId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    EXEC(N'CREATE UNIQUE INDEX [UserNameIndex] ON [AspNetUsers] ([NormalizedUserName]) WHERE [NormalizedUserName] IS NOT NULL');
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_AuditEvent_At] ON [AuditEvent] ([At]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE UNIQUE INDEX [IX_Client_Name] ON [Client] ([Name]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_DownloadLink_ClientId_ExpiresAt] ON [DownloadLink] ([ClientId], [ExpiresAt]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_DownloadLink_PublicationId] ON [DownloadLink] ([PublicationId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_Publication_ClientId_StudyId_Period] ON [Publication] ([ClientId], [StudyId], [Period]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_Publication_StudyId] ON [Publication] ([StudyId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_ResultArtifact_ClientId_StudyId_Period_Kind] ON [ResultArtifact] ([ClientId], [StudyId], [Period], [Kind]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_ResultArtifact_StudyId] ON [ResultArtifact] ([StudyId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_SourceFile_ClientId_StudyId_Sha256] ON [SourceFile] ([ClientId], [StudyId], [Sha256]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_SourceFile_StudyId] ON [SourceFile] ([StudyId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_Study_ClientId_Id] ON [Study] ([ClientId], [Id]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_UserStudyAccess_ClientId_StudyId] ON [UserStudyAccess] ([ClientId], [StudyId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_UserStudyAccess_StudyId] ON [UserStudyAccess] ([StudyId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_Wave_ClientId_StudyId_Period] ON [Wave] ([ClientId], [StudyId], [Period]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    CREATE INDEX [IX_Wave_SourceFileId] ON [Wave] ([SourceFileId]);
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    EXEC(N'CREATE TRIGGER [TR_AuditEvent_SoloInsertar] ON [AuditEvent] INSTEAD OF UPDATE, DELETE AS
    BEGIN
        SET NOCOUNT ON;
        IF EXISTS (SELECT 1 FROM deleted) THROW 51000, ''La auditoría solo admite altas.'', 1;
    END')
END;

IF NOT EXISTS (
    SELECT * FROM [__EFMigrationsHistory]
    WHERE [MigrationId] = N'20261226192001_Inicial'
)
BEGIN
    INSERT INTO [__EFMigrationsHistory] ([MigrationId], [ProductVersion])
    VALUES (N'20261226192001_Inicial', N'10.0.16');
END;

COMMIT;
GO

