.. Copyright 2022-2026 The Ramble Authors

   Licensed under the Apache License, Version 2.0 <LICENSE-APACHE or
   https://www.apache.org/licenses/LICENSE-2.0> or the MIT license
   <LICENSE-MIT or https://opensource.org/licenses/MIT>, at your
   option. This file may not be copied, modified, or distributed
   except according to those terms.

.. _getting_started:

===============
Getting Started
===============

----------------
What is Ramble?
----------------

Ramble stands for Reproducible And Measurable Benchmarks in a Layered Environment.

Ramble is a multi-platform experimentation framework to increase exploration
productivity and improve reproducibility. Ramble is capable of driving software
installation, acquiring input files, configuring experiments, and extracting results.
It works on Linux, macOS, and many supercomputers.

Ramble can be used to configure a variety of experiments for applications. These
can include anything from:

* Scientific parameter sweeps
* Performance focused scaling studies
* Compiler flag sweeps

.. _why-ramble:

------------
Why Ramble?
------------

Ramble was created to accelerate productivity, improve experiment portability,
and increase reproducibility across computational workloads.

To **accelerate productivity**, Ramble handles the full experiment
lifecycle—from installing software and acquiring inputs to execution and
analysis—making it easier to manage large sets of experiments and run complex,
multi-dimensional explorations across both parameter sweeps and software
changes.

To **improve experiment portability**, Ramble captures domain knowledge in
portable, reusable definitions (:doc:`applications <application_list>`,
:doc:`package managers <package_managers>`,
:doc:`workflow managers <workflow_managers>`, and
:ref:`modifiers <modifiers-config>`). Sharing these definitions makes it easier
to exchange experiments across teams and systems and lowers the barrier to
exploring new fields.

To **increase reproducibility**, Ramble captures experimental context and
provenance alongside performance metrics inside a self-contained
:doc:`workspace <workspace>`, using strongly defined output formats that make
:doc:`results <results>` easier to discover, compare, and verify.

--------------------
System Requirements
--------------------

Ramble requires Python 3.6.8 or greater. If your experiments use a package
manager (such as `Spack <https://spack.io/about/#install-spack>`_, EESSI, or
Environment Modules), that tool must also be available on the system; see
:doc:`package_managers` for details.

Ramble's Python dependencies are listed in the top-level ``requirements.txt``
file.

For Ramble developers, additional linting and testing dependencies (used by
``ramble style`` and ``ramble unit-test``) are listed in
``requirements-dev.txt``.

-------------
Installation
-------------

There are two ways to install Ramble. The first, and recommended, approach is to
clone its `github repository <https://github.com/Ramble-Project/ramble>`_.
This can be done with:

.. code-block:: console

    $ git clone -c feature.manyFiles=true https://github.com/Ramble-Project/ramble.git

By default, this will checkout the ``develop`` branch, which is the most
up-to-date version of Ramble. Several tags, as well as the ``main`` branch
(which contains the latest tag) can provide a more stable experience.

The second approach is to download one of the releases from
`Ramble's releases page <https://github.com/Ramble-Project/ramble/releases>`_.

Once Ramble is available on your system, its python dependencies can be
installed using the ``requirements.txt`` file included in the root of Ramble's
source directory.

To install this, you can use:

.. code-block:: console

    $ pip install -r requirements.txt

However, the exact command will depend on your environment. For systems without
internet access, see :ref:`offline-installation`.

^^^^^^^^^^^^^^
Shell Support
^^^^^^^^^^^^^^

Once you have cloned Ramble, we recommend sourcing the appropriate script for your shell:

.. code-block:: console

   # For bash/zsh/sh
   $ . ramble/share/ramble/setup-env.sh

   # For tcsh/csh
   $ source ramble/share/ramble/setup-env.csh

   # For fish
   $ . ramble/share/ramble/setup-env.fish

That's it! You're ready to use Ramble.

Sourcing these files will put the ``ramble`` command in your ``PATH``.

If you do not want to use Ramble's shell support, you can always just run the
``ramble`` command directly from ``ramble/bin/ramble``.

When the ``ramble`` command is executed, it searches for an appropriate Python
interpreter to use, which can be explicitly overridden by setting the
``RAMBLE_PYTHON`` environment variable. When sourcing the appropriate shell
setup script, ``RAMBLE_PYTHON`` will be set to the interpreter found at
sourcing time, ensuring future invocations of the ``ramble`` command will
continue to use the same consistent python version regardless of changes in the
environment.

.. _offline-installation:

^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
Offline and Air-Gapped Installation
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

To install Ramble and its Python dependencies on a system without internet
access (such as an air-gapped HPC cluster), download Ramble and a local
wheelhouse of its dependencies on an internet-connected staging machine,
transfer them to the air-gapped system, and install from the local directory
with ``pip``.

1. **Prepare Ramble and its dependencies on an internet-connected machine**

   First, clone the Ramble repository (or download a release archive from
   `Ramble's releases page <https://github.com/Ramble-Project/ramble/releases>`_):

   .. code-block:: console

       $ git clone -c feature.manyFiles=true https://github.com/Ramble-Project/ramble.git

   Next, download Ramble's Python dependencies into a local wheelhouse
   directory:

   * **Same OS, CPU architecture, and Python version as the target system:**

     .. code-block:: console

         $ pip download -r ramble/requirements.txt -d ./ramble_wheelhouse

     If any package lacks a prebuilt wheel for your platform and downloads as a
     source archive (``.tar.gz``), build wheels on the matching staging machine
     instead so the air-gapped system does not need build tools or network
     access during installation:

     .. code-block:: console

         $ pip wheel -r ramble/requirements.txt -w ./ramble_wheelhouse

   * **Different OS, CPU architecture, or Python version (cross-platform download):**

     Several packages in ``requirements.txt`` (such as ``numpy``, ``scipy``,
     ``pandas``, ``matplotlib``, and ``grpcio``) include compiled binary
     extensions. If your staging machine differs from the air-gapped target
     (for example, staging on macOS for a Linux cluster), check the target
     system's Python version (``python3 --version``), CPU architecture
     (``uname -m``), and glibc version on Linux (``ldd --version``), then pass
     explicit target flags to ``pip download``:

     .. code-block:: console

         $ pip download -r ramble/requirements.txt -d ./ramble_wheelhouse \
             --platform manylinux2014_x86_64 \
             --python-version 3.11 \
             --implementation cp \
             --only-binary=:all:

     Adjust ``--platform`` and ``--python-version`` to match the air-gapped
     system (for example, ``manylinux2014_aarch64`` for ARM64 Linux or
     ``manylinux_2_28_x86_64`` on systems with glibc 2.28 or newer; multiple
     ``--platform`` flags may be provided if needed). Alternatively, run
     ``pip download`` or ``pip wheel`` inside a container matching the target
     Linux distribution, architecture, and Python version.

   .. note::

       If you also plan to run Ramble's unit tests or linters offline, repeat
       the download step with ``ramble/requirements-dev.txt`` or
       ``ramble/requirements-pinned.txt``.

2. **Transfer the files to the air-gapped system**

   Package the Ramble directory and wheelhouse together and copy the archive to
   the air-gapped system using your site's approved transfer mechanism:

   .. code-block:: console

       $ tar czf ramble-offline.tar.gz ramble ramble_wheelhouse

3. **Create a virtual environment and install offline**

   On the air-gapped system, extract the archive, create a Python virtual
   environment (``venv`` uses Python's bundled ``ensurepip`` wheels and does
   not require network access), and install the dependencies from the local
   wheelhouse with ``--no-index`` and ``--find-links``:

   .. code-block:: console

       $ tar xzf ramble-offline.tar.gz
       $ python3 -m venv ramble/env
       $ . ramble/env/bin/activate
       $ pip install --no-index --find-links=./ramble_wheelhouse -r ramble/requirements.txt

   If ``uv`` is installed on the air-gapped system, you can equivalently run:

   .. code-block:: console

       $ uv pip install --offline --no-index --find-links=./ramble_wheelhouse -r ramble/requirements.txt

4. **Enable shell support and verify the installation**

   While the virtual environment is activated, source Ramble's shell setup
   script so ``RAMBLE_PYTHON`` is pinned to the virtual environment's
   interpreter, then verify ``ramble`` runs:

   .. code-block:: console

       $ . ramble/share/ramble/setup-env.sh
       $ ramble --version

.. note::

    The steps above cover Ramble's own Python dependencies. To pre-stage
    experiment input files and Spack software source archives for offline
    workspaces, see :ref:`Ramble mirrors <mirror-config>`.

-------------
Command Help
-------------

To get information on the available commands, you can execute:

.. code-block:: console

    $ ramble help --all


For help with sub-commands, the ``-h`` flag can be used:

.. code-block:: console

   $ ramble <subcommand> -h

^^^^^^^^^^^^^^^^
Debugging Ramble
^^^^^^^^^^^^^^^^

When an issue occurs while running Ramble, it can be useful to get additional
debugging information. To enable the debugging mode in Ramble, you can use the
``-d`` global option, as follows:

.. code-block:: console

    $ ramble -d <subcommand>
    or;
    $ ramble --debug <subcommand>

---------------------
Defined Applications
---------------------

In order to get information about the available applications defined within
``ramble``, you can use the command:

.. code-block:: console

   $ ramble list

This command uses filtering to search the defined applications, e.g.:

.. code-block:: console

   $ ramble list hpl

will list ``hpl``, ``intel-hpl``, and other versions of ``hpl``.

Available applications can be filtered using tags, e.g.:

.. code-block:: console

    $ ramble list -t weather

will list ``wrf``, ``ufs-weather-model``, and other applications tagged with
``weather``. The available tags can be seen with:

.. code-block:: console

    $ ramble attributes --tags --all

---------------------
Application Workloads
---------------------

To get detailed information about an application, you can use the command:

.. code-block:: console

    $ ramble info <application>

For example:

.. code-block:: console

    $ ramble info hpl

Will show that ``hpl`` has two workloads

* ``standard``
* ``calculator``

that experiments can be generated from. The ``ramble info`` command can also be
used to see what variables each workload has, and potentially some suggested
values for variables with a limited set of allowed values.

.. _ramble-workspaces:

------------------
Ramble Workspaces
------------------

To configure experiments, you need to use a Ramble workspace. A workspace is a
self contained directory that contains configuration files, template files, and
eventually will contain software environments, input files, and experiment
execution directories.

Workspaces fall into one of two categories:

Named Workspaces (created with ``ramble workspace create <name>``) are located
in ``$ramble/var/ramble/workspaces/<workspace_name>``. These workspaces can be managed
with other ramble commands directly (e.g. ``ramble workspace remove <name>``).

Anonymous Workspaces (created with ``ramble workspace create -d <path>``) are
located in the provided path, and need to be managed independently of ramble
commands.

A workspace can be selected when executing ``ramble`` through the use of the
``-w`` and ``-D`` flags.

^^^^^^^^^^^^^^^^^^^^
Creating Workspaces
^^^^^^^^^^^^^^^^^^^^

To create a new Ramble workspace, you can use:

.. code-block:: console

    $ ramble workspace create <name>
    $ ramble workspace create -d <path>

You can pass ``-a`` to ``ramble workspace create`` to create a new workspace
and immediately activate it (for named workspaces, this fails if the workspace
already exists).

Once a workspace is created, you can activate the workspace. This allows some
subsequent commands to work without explicitly passing in a workspace. This
is done through:

.. code-block:: console

    $ ramble workspace activate <name_or_path>

Alternatively, pass ``--create`` to ``ramble workspace activate`` to create
the workspace if it does not already exist, or simply activate it if it does:

.. code-block:: console

    $ ramble workspace activate --create <name>
    $ ramble workspace activate --create -d <path>

With an activated workspace, you can get information about the workspace with:

.. code-block:: console

    $ ramble workspace info

^^^^^^^^^^^^^^^^^^^^^^^^
Configuring A Workspace
^^^^^^^^^^^^^^^^^^^^^^^^

Within the created workspace, a ``configs`` directory is created to house the
configuration files.

A newly created workspace will contain:

.. code-block:: console

   - configs
     | - ramble.yaml
     | - execute_experiment.tpl

The ``ramble.yaml`` file contains the configuration of the workspace. Any file
placed in this ``configs`` directory with the extension ``.tpl`` will generate
a "rendered" version within every experiment directory.

These files can be edited with your favorite editor, or through the command:

.. code-block:: console

    $ ramble workspace edit

Flags exist to control whether you want to edit a template file, or the
configuration file.

Ramble automatically defines variables for each template file found in the
``configs`` directory. The variable name is the template's path relative to
the ``configs`` directory, without the ``.tpl`` extension. Its value contains the path to the rendered file
within every experiment directory.

For example, a template named ``configs/execute_experiment.tpl`` will define
a variable ``{execute_experiment}`` that expands to the path of the generated
file within the experiment directory (more explicitly,
``{experiment_run_dir}/execute_experiment``).

^^^^^^^^^^^^^^^^^^^^^^^^^
Concretizing A Workspace
^^^^^^^^^^^^^^^^^^^^^^^^^

After configuring a workspace with applications, workloads, and experiments,
Ramble can be used to inject default software configurations for the requested
experiments. To do this, you can use:

.. code-block:: console

    $ ramble workspace concretize

This will fill out the ``software`` dictionary within the ``ramble.yaml`` file
with defaults. The defaults can be configured however you want before
installing the actual software.

^^^^^^^^^^^^^^^^^^^^^^^
Setting Up A Workspace
^^^^^^^^^^^^^^^^^^^^^^^

Once a workspace is concretized, it can be set up. This process is executed through:

.. code-block:: console

    $ ramble workspace setup

The setup action will:
 - Install required / requested software
 - Download required input files
 - Create and configure experiment directories
 - Create the ``all_experiments`` script

^^^^^^^^^^^^^^^^^^^^^^
Executing Experiments
^^^^^^^^^^^^^^^^^^^^^^

After the workspace is set up, its experiments can be executed. The two methods
to run the experiments are:

.. code-block:: console

    $ ramble on
   or;
    $ ./all_experiments

^^^^^^^^^^^^^^^^^^^^^^
Analyzing Experiments
^^^^^^^^^^^^^^^^^^^^^^

Once the experiments within a workspace are complete, the experiments can be
analyzed. This is done through:

.. code-block:: console

    $ ramble workspace analyze

This creates a ``results`` file in the root of the workspace that contains
extracted figures of merit.

^^^^^^^^^^^^^^^^^^^^^^
Archiving A Workspace
^^^^^^^^^^^^^^^^^^^^^^

Ramble can create an archive of a workspace. This is a self contained copy of various important aspects of the workspace, including:
 - All files in the ``configs`` directory
 - Rendered templates in the experiment directories
 - Files that would have figures of merit extracted
 - Auxiliary files that an application lists for archival
 - All generated spack.yaml files

You can archive a workspace with:

.. code-block:: console

    $ ramble workspace archive

And you can create a tar-ball with:

.. code-block:: console

    $ ramble workspace archive -t

-----------
Next Steps
-----------

Once Ramble is installed, continue with the hands-on :doc:`tutorials` to build
and run your first experiments, or see :doc:`workspace_config` for a reference
on configuring ``ramble.yaml``.
