# Python API

Reference for the main public classes and functions, generated from the source docstrings.
For usage, see the User Guide and Data pages.

## Entry points and configuration

::: sopran.config.use

::: sopran.config.using

::: sopran.config.save_user

::: sopran.core.config.resolve_store_roots

::: sopran.core.config.resolve_download_mode

::: sopran.core.config.default_project_root

::: sopran.core.view.view

::: sopran.core.loaders.load

## Time ranges

::: sopran.core.time.TimeRange

::: sopran.core.time.period

::: sopran.core.time.day

::: sopran.core.time.month

::: sopran.core.time.year

## Analysis conditions

::: sopran.core.view.View

::: sopran.core.view.ViewSelection

::: sopran.core.view.ViewContext

::: sopran.core.project.Project

::: sopran.core.project.Case

::: sopran.core.project.ProjectArtifact

::: sopran.core.project.ProjectCaseRecord

## Data

::: sopran.core.data.SopranArray

::: sopran.core.tables.SopranTables

::: sopran.core.availability.Availability

::: sopran.core.availability.MissingUnit

::: sopran.core.plan.LoadPlan

::: sopran.core.plan.PlannedFile

::: sopran.missions.kaguya.mission.Kaguya

::: sopran.missions.kaguya.data.KaguyaPaceData

::: sopran.missions.artemis.mission.Artemis

::: sopran.missions.ace.mission.Ace

::: sopran.missions.lunar_prospector.mission.LunarProspector

::: sopran.missions.omni.hourly.Omni

::: sopran.missions.wind.mission.Wind

::: sopran.missions.blue_ghost.mission.BlueGhost

::: sopran.missions.chandrayaan1.mission.Chandrayaan1

::: sopran.missions.chandrayaan3.Chandrayaan3

::: sopran.missions.apollo.Apollo

::: sopran.missions.ladee.Ladee

::: sopran.missions.im1.Im1

::: sopran.bodies.moon.Moon

::: sopran.maps.Region

::: sopran.maps.RasterLayer

::: sopran.maps.RasterSpec

## Plotting

::: sopran.core.plotting.line

::: sopran.core.plotting.lines

::: sopran.core.plotting.spectrogram

::: sopran.core.plotting.histogram

::: sopran.core.plotting.stack

::: sopran.core.plotting.PlotItem

::: sopran.core.plotting.PlotOverlay

::: sopran.core.plotting.PlotStack

::: sopran.core.plotting.PlotPlan

::: sopran.core.plotting.PlotArtifact

::: sopran.core.plotting.PlotResult

::: sopran.core.plotting.QuicklookResult

::: sopran.core.pages.InfoPage

::: sopran.core.pages.GuidePage

## Time alignment

::: sopran.core.alignment.time_bins

::: sopran.core.alignment.align

::: sopran.core.resampling.resample_like

::: sopran.core.resampling.ResampleLikeMethod

::: sopran.core.data.rebin

::: sopran.core.alignment.TimeBins

::: sopran.core.alignment.SampleTable

::: sopran.core.alignment.SampleSpec

::: sopran.core.alignment.AlignmentResult

::: sopran.core.alignment.FeatureMatrix

## Matching

::: sopran.core.matching.match

::: sopran.core.matching.MatchResult

::: sopran.core.positions.Positions

## Coordinate frames

::: sopran.frames.FrameContext

::: sopran.frames.FrameTransformPlan

::: sopran.frames.normalize_frame

::: sopran.frames.moon_spice_kernels

::: sopran.frames.moon_spice_kernel_plan

## Store

::: sopran.core.store.Store

::: sopran.core.store.DatasetRecord

::: sopran.core.database.Database

::: sopran.core.database.ProductRef

::: sopran.core.events.EventCatalog

::: sopran.core.archive.ArchiveFiles

::: sopran.core.archive.FileResult

::: sopran.core.raw_layout.plan_raw_migration

::: sopran.core.raw_layout.apply_raw_migration

::: sopran.core.raw_layout.revert_raw_migration

::: sopran.core.raw_layout.register_raw_layout_rule

::: sopran.core.raw_layout.prefix_rule

::: sopran.core.raw_layout.RawLocation

## Batch pipelines

::: sopran.core.pipeline.Pipeline

::: sopran.core.pipeline.PipelineBackend

::: sopran.core.pipeline.PipelineResult

## Schemas

::: sopran.core.schema.InstrumentSchema

::: sopran.core.schema.VariableSchema

::: sopran.core.schema.validate_schema

::: sopran.schema_docs.builtin_schemas

::: sopran.schema_docs.schema_reference_markdown

## Registering data sources

::: sopran.core.sources.register_source

::: sopran.core.sources.source_names

::: sopran.core.pages.Documented

::: sopran.core.contract.DataSource

::: sopran.core.contract.Instrument

::: sopran.core.contract.DataEndpoint

::: sopran.core.contract.contract_problems

## Exceptions

::: sopran.core.errors
